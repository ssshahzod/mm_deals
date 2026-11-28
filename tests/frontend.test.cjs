// API contract and view logic checks; not a substitute for browser QA.
const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const elements=new Map(), listeners={}, calls=[];
const element=()=>({innerHTML:'',textContent:'',classList:{add(){},remove(){}},addEventListener(){},showModal(){},close(){},setAttribute(){},scrollIntoView(){},querySelectorAll:()=>[],querySelector:()=>null,prepend(){}});
const currentUser={id:1,name:'Дилер',role:'dealer'};
const reference={id:'1',name:'Банк',code:'7728168971',type:'Банк',status:'Активен',updated:'2026-11-28'};
const deal={id:'SD-000184',creatorId:1,creatorName:'Дилер',verifierName:'',version:1,name:'Банк',type:'Срочный',direction:'Размещение',currency:'RUB',amount:'500000000.01',rate:'12.123456',start:'2026-11-28',registered:'',end:'',status:'Черновик',ticket:'',approval:'',payments:[],counterpartyId:1,typeId:1,directionId:1,currencyId:1};
const bootstrap={user:currentUser,deals:[deal],directories:{counterparties:[reference],types:[{...reference,name:'Срочный'}],directions:[{...reference,name:'Размещение'}],currencies:[{...reference,name:'Рубль',code:'RUB'}],users:[]},operations:[]};
let loggedIn=true, rejectNext=false;
const context={console,Intl,Date,URL,Blob,setTimeout:()=>0,clearTimeout(){},location:{hash:'#deals'},window:{addEventListener(){},scrollTo(){}},
 FormData:class{constructor(form){return Object.entries(form.data)}},
 fetch:async(path,options)=>{calls.push({path,...options});if(rejectNext){rejectNext=false;return{ok:false,status:422,json:async()=>({error:'Ошибка суммы',fields:{amount:'Недопустимое значение'}})}}return{ok:true,status:200,json:async()=>path==='/api/auth/session'?{user:loggedIn?currentUser:null,csrf:'test-csrf'}:path==='/api/bootstrap'?bootstrap:{...deal,id:'SD-NEW'}}},
 document:{querySelector(s){if(!elements.has(s))elements.set(s,element());return elements.get(s)},querySelectorAll:()=>[],addEventListener(name,fn){listeners[name]=fn},createElement:element}};
vm.createContext(context);
vm.runInContext(readFileSync('static/app.js','utf8'),context);
const run=source=>vm.runInContext(source,context);
(async()=>{
 await run('startup');
 assert.match(elements.get('#app').innerHTML,/SD-000184/);
 assert.equal(run('filteredDeals().length'),1);
 assert.equal(run("filters.q='missing'; filteredDeals().length"),0);
 assert.equal(run("esc('<script>')"),'&lt;script&gt;');
 assert.equal(run("money('999999999999999999.01')").replace(/\s/g,''),'999999999999999999,01');
 for(const route of ['#deals','#directories','#operations','#deal/SD-000184','#edit/SD-000184','#new']){
  run(`location.hash=${JSON.stringify(route)}; resetFilters(); render()`);
  assert.ok(elements.get('#app').innerHTML.length>200,route);
 }
 assert.match(elements.get('#app').innerHTML,/name="counterpartyId"/);
 assert.doesNotMatch(elements.get('#app').innerHTML,/name="registered"/);
 const form={...element(),id:'deal-form',data:{counterpartyId:'1',currencyId:'1',typeId:'1',directionId:'1',amount:'999999999999999999.01',rate:'12.123456',start:'2026-11-28',end:''}};
 await listeners.submit({target:form,preventDefault(){}});
 const creation=calls.find(x=>x.path==='/api/deals'&&x.method==='POST');
 assert.ok(creation);
 assert.equal(creation.headers['X-CSRF-Token'],'test-csrf');
 const body=JSON.parse(creation.body);
 assert.equal(body.counterpartyId,1);
 assert.equal(body.amount,'999999999999999999.01');
 assert.equal(body.rate,'12.123456');
 assert.equal(context.location.hash,'deal/SD-NEW');
 rejectNext=true;
 await assert.rejects(run("api('/deals','POST',{})"),/Ошибка суммы/);
 loggedIn=false;
 await run('initialize()');
 assert.match(elements.get('#app').innerHTML,/Вход в MM Deals/);
 assert.doesNotMatch(elements.get('#app').innerHTML,/SD-000184/);
 console.log('Passed: API initialization, login view, screens, filters, escaping, exact decimal/ID payloads, CSRF and server errors.');
})().catch(error=>{console.error(error);process.exitCode=1});
