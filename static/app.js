'use strict';
const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = n => {const [whole,fraction='']=String(n).split('.');const tail=fraction.replace(/0+$/,'');return BigInt(whole||'0').toLocaleString('ru-RU')+(tail?','+tail:'');};
const date = s => s ? s.slice(0,10).split('-').reverse().join('.') : '—';
const today = () => new Date().toLocaleDateString('sv-SE');
const directions = ['Привлечение','Размещение'];
const statuses = ['Активна','Закрыта','Черновик','На проверке','Внимание'];
let db={deals:[],directories:{counterparties:[],types:[],directions:[],currencies:[],users:[]},operations:[]};
let user=null, csrf='', busy=false;
let role='dealer', tab='counterparties', page=1, sortAsc=true;
let filters={q:'',status:'',type:'',direction:'',period:'',user:''};
function toast(message){$('#toast').textContent=message;$('#toast').classList.add('visible');clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').classList.remove('visible'),3500);}
async function api(path,method='GET',data){
 const response=await fetch('/api'+path,{method,credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},...(data?{body:JSON.stringify(data)}:{})});
 const result=await response.json();
 if(!response.ok){
  if(response.status===401&&path!=='/auth/login'){user=null;render();}
  const error=new Error(result.error||'Ошибка запроса');
  error.status=response.status;
  error.fields=result.fields||{};
  throw error;
 }
 return result;
}
async function refresh(){db=await api('/bootstrap');user=db.user;role=user.role;}
function loginView(){return `<section class="card login-card"><h1>Вход в MM Deals</h1><p class="muted">Введите учетные данные, созданные администратором.</p><form id="login-form"><div class="fields"><div class="field span-all"><label for="username">Логин</label><input id="username" name="username" autocomplete="username" required maxlength="80"></div><div class="field span-all"><label for="password">Пароль</label><input id="password" name="password" type="password" autocomplete="current-password" required maxlength="256"></div></div><p id="login-error" role="alert" class="field-error"></p><button class="button primary" type="submit">Войти</button></form></section>`;}
async function initialize(){try{const auth=await api('/auth/session');csrf=auth.csrf;user=auth.user;if(user)await refresh();render();}catch(error){$('#app').innerHTML=`<section class="card"><h1>Не удалось подключиться</h1><p>${esc(error.message)}</p><button class="button primary" data-action="retry">Повторить</button></section>`;}}
function refs(kind,current){return db.directories[kind].filter(x=>x.status==='Активен'||String(x.id)===String(current)).map(x=>({value:String(x.id),label:kind==='currencies'?x.code:x.name}));}
function badge(s){return `<span class="badge ${['Активна','Подтвержден','Подтверждена','Активен'].includes(s)?'green':['На согласовании','На проверке','Внимание'].includes(s)?'yellow':['Отклонен','Возвращена на доработку'].includes(s)?'red':''}">${esc(s)}</span>`;}
function button(label,action,primary=false,extra=''){return `<button type="button" class="button ${primary?'primary':''}" data-action="${action}" ${extra}>${label}</button>`;}
function options(values,current='',placeholder=''){return (placeholder?`<option value="">${placeholder}</option>`:'')+values.map(v=>{const value=typeof v==='object'?v.value:v;const label=typeof v==='object'?v.label:v;return `<option value="${esc(value)}" ${String(value)===String(current)?'selected':''}>${esc(label)}</option>`;}).join('');}
function selectFilter(key,label,values){return `<select aria-label="${label}" data-filter="${key}">${options(values,filters[key],label)}</select>`;}
function search(placeholder){return `<input class="search" aria-label="${placeholder}" data-filter="q" value="${esc(filters.q)}" placeholder="${placeholder}">`;}
function table(headers,rows){return `<div class="table-wrap"><table><thead><tr>${headers.map(h=>`<th scope="col">${h}</th>`).join('')}</tr></thead><tbody>${rows.length?rows.join(''):`<tr><td class="empty" colspan="${headers.length}">Ничего не найдено. Попробуйте изменить фильтры.</td></tr>`}</tbody></table></div>`;}
function row(cells){return `<tr>${cells.map(c=>`<td>${c}</td>`).join('')}</tr>`;}
function paginate(items){const pages=Math.max(1,Math.ceil(items.length/8));page=Math.min(page,pages);return items.slice((page-1)*8,page*8);}
function pager(count){const pages=Math.max(1,Math.ceil(count/8));return `<div class="pagination"><span>${count?`Показано ${(page-1)*8+1}–${Math.min(page*8,count)} из ${count}`:'0 записей'}</span> · ${Array.from({length:pages},(_,i)=>`<button aria-label="Страница ${i+1}" ${page===i+1?'aria-current="page"':''} class="${page===i+1?'active':''}" data-page="${i+1}">${i+1}</button>`).join('')}</div>`;}
const dealLink=d=>`<a class="table-link" href="#deal/${encodeURIComponent(d.id)}">${esc(d.id)}</a>`;
function filteredDeals(){return db.deals.filter(d=>(!filters.q||[d.id,d.name,d.ticket].some(v=>v.toLowerCase().includes(filters.q.toLowerCase())))&&(!filters.status||d.status===filters.status)&&(!filters.type||d.type===filters.type)&&(!filters.direction||d.direction===filters.direction)&&(!filters.period||d.start.slice(0,7)===filters.period)).sort((a,b)=>sortAsc?a.id.localeCompare(b.id):b.id.localeCompare(a.id));}
function dealsView(){const data=filteredDeals();return `<header><h1>Сделки</h1><div class="actions">${button('▤ Создать отчёт по сделкам','export')}${button('+ Создать сделку','new',true)}</div></header><div class="filters">${search('Поиск по номеру, контрагенту или тикету')}${selectFilter('status','Статус',statuses)}${selectFilter('type','Тип сделки',[...new Set(db.deals.map(d=>d.type))])}${selectFilter('direction','Направление',directions)}<input type="month" aria-label="Период заключения" data-filter="period" value="${filters.period}"></div>${table(['<button class="sort" data-action="sort">№ сделки '+(sortAsc?'⌃':'⌄')+'</button>','Контрагент','Тип депозита','Направление','Сумма / ставка','Валюта','Заключена','Регистрация','Закрытие','Статус'],paginate(data).map(d=>row([dealLink(d),esc(d.name),esc(d.type),esc(d.direction),`${money(d.amount)}<span class="rate">${money(d.rate)} %</span>`,esc(d.currency),date(d.start),date(d.registered),date(d.end),esc(d.status)])))}${pager(data.length)}`;}
function directoriesView(){let data=db.directories[tab].filter(d=>(!filters.q||[d.name,d.code].some(v=>v.toLowerCase().includes(filters.q.toLowerCase())))&&(!filters.type||d.type===filters.type)&&(!filters.status||d.status===filters.status));return `<header><h1>Справочники</h1>${tab==='users'?'<span class="muted">Учетные записи создаются через CLI</span>':button('+ Добавить запись','directory-new',true)}</header><div class="tabs" role="tablist" aria-label="Справочники">${Object.entries({counterparties:'Контрагенты',types:'Типы сделок',directions:'Направления сделок',currencies:'Валюты',...(role==='admin'?{users:'Пользователи'}:{})}).map(([key,label])=>`<button role="tab" aria-selected="${key===tab}" class="${key===tab?'active':''}" data-tab="${key}">${label}</button>`).join('')}</div><div class="filters">${search('Поиск по названию, ИНН или коду')}${selectFilter('type','Тип',[...new Set(db.directories[tab].map(d=>d.type))])}${selectFilter('status','Статус',['Активен','Архивный','На проверке'])}</div>${table(['Наименование',tab==='counterparties'?'ИНН':'Код','Тип','Статус','Дата обновления','Действия'],paginate(data).map(d=>row([esc(d.name),esc(d.code),esc(d.type),esc(d.status),date(d.updated),tab==='users'?'—':`<button class="table-link" data-edit-record="${esc(d.id)}">Редактировать</button>`])))}${pager(data.length)}`;}
function operationsView(){
 const operations=db.operations.map(op=>op.type==='Подтверждение тикета'
  ? {...op,type:'Подтверждение сделки',description:op.description.replace(/^Подтвержден тикет /,'Сделка подтверждена. Тикет ')}
  : op);
 const data=operations.filter(o=>(!filters.q||[o.description,o.object].some(v=>v.toLowerCase().includes(filters.q.toLowerCase())))&&(!filters.type||o.type===filters.type)&&(!filters.user||o.user===filters.user)&&(!filters.period||o.at.slice(0,10)===filters.period));return `<header><h1>Операции</h1></header><div class="filters"><input type="date" aria-label="Дата операции" data-filter="period" value="${filters.period}">${selectFilter('type','Тип операции',[...new Set(operations.map(o=>o.type))])}${selectFilter('user','Пользователь',[...new Set(operations.map(o=>o.user))])}${search('Поиск по описанию')}</div>${table(['Дата и время','Пользователь','Тип операции','Объект','Описание'],paginate(data).map(o=>row([`${date(o.at)} ${esc(o.at.slice(11,16))}`,esc(o.user),esc(o.type),db.deals.some(d=>d.id===o.object)?dealLink({id:o.object}):esc(o.object),esc(o.description)])))}${pager(data.length)}`;}
const info=(label,value)=>`<div><span class="info-label">${label}</span><div class="info-value">${esc(value)}</div></div>`;
const reviewLabel = status => ({
 'Подтвержден':'Подтверждена',
 'Отклонен':'Возвращена на доработку',
})[status] || status;
function detailView(d){return `<div class="breadcrumb"><a href="#deals">Сделки</a> / ${esc(d.id)}</div><header><div class="actions"><h1>Карточка сделки ${esc(d.id)}</h1>${badge(d.status)}</div><div class="actions">${button('Редактировать','edit')}${button('▤ Создать отчёт','export-one',true)}</div></header><div class="detail-grid"><section class="card"><h2 class="divider">Общая информация</h2><div class="fields">${info('Контрагент',d.name)}${info('Тип депозита',d.type)}${info('Направление сделки',d.direction)}${info('Сумма сделки',money(d.amount)+' '+d.currency)}${info('Валюта',d.currency)}${info('Процентная ставка',money(d.rate)+' % годовых')}</div><div class="date-strip"><span>Заключена: ${date(d.start)}</span><span>Зарегистрирована: ${date(d.registered)}</span><span>Закрытие: ${date(d.end)}</span></div></section><section class="card"><h2 class="divider">Ход сделки</h2><ul class="timeline"><li>Заключена<small>${date(d.start)} · ${esc(d.name)}</small></li><li class="${d.registered?'':'pending'}">${d.registered?'Зарегистрирована':'Ожидает регистрации'}<small>${date(d.registered)}</small></li><li class="${d.status==='Закрыта'?'':'pending'}">${d.status==='Закрыта'?'Закрыта':'Ожидается закрытие'}<small>${date(d.end)}</small></li></ul></section></div><section class="card"><h2>Согласование сделки</h2>${d.ticket?`<div class="detail-grid"><div class="inset fields">${info('Номер тикета',d.ticket)}${info('Дата создания',date(d.ticketDate||d.start))}${info('Инициатор',d.creatorName)}${info('Проверяющий',d.verifierName||'Не назначен')}${info('Статус проверки',reviewLabel(d.approval))}${info('Сведения о подтверждении',d.confirmed||'—')}</div><div class="approval"><h3>Решение по сделке</h3>${badge(reviewLabel(d.approval))}${d.rejectionReason?`<p>Причина возврата: ${esc(d.rejectionReason)}</p>`:''}<p>Действия доступны позиционеру</p><div class="actions">${d.approval==='На согласовании'?button('✓ Подтвердить сделку','approve',true)+button('× Вернуть на доработку','reject'):['Отклонен','Требует проверки'].includes(d.approval)?button('Повторная проверка','submit',true):'<span class="muted">Сделка подтверждена</span>'}</div></div></div>`:`<p class="muted">Тикет будет сформирован при передаче сделки на проверку.</p>${button('Передать на проверку','submit',true)}`}</section><section class="card"><div class="card-header"><h2>Платежи по сделке</h2>${button('+ Создать платёж','payment',true)}</div>${table(['№ платежа','Дата','Сумма','Валюта','Счёт НОСТРО','Направление','Статус'],d.payments.map(p=>row([esc(p.id),date(p.date),money(p.amount),esc(p.currency),esc(p.account),esc(p.direction),esc(p.status)])))}<footer class="muted">Платежей: ${d.payments.length}</footer></section>`;}
function field(label,name,value='',type='text',required=false,values=null){return `<div class="field"><label for="f-${name}">${label}${required?' *':''}</label>${values?`<select id="f-${name}" name="${name}" ${required?'required':''}>${options(values,value)}</select>`:`<input id="f-${name}" name="${name}" type="${type}" value="${esc(value)}" ${required?'required':''} ${type==='number'?'min="0" step="any"':''}>`}<span class="field-error" id="err-${name}"></span></div>`;}
function editView(d){const fresh=!d;d=d||{id:'Будет присвоен',status:'Черновик',currency:'RUB',start:today()};return `<div class="breadcrumb"><a href="#deals">Сделки</a> / ${fresh?'Создание':`<a href="#deal/${d.id}">${d.id}</a> / Редактирование`}</div><form id="deal-form"><header class="deal-form-header"><div class="actions"><h1>${fresh?'Создание сделки':'Редактирование сделки '+esc(d.id)}</h1>${badge(d.status)}</div><div class="deal-form-controls"><div class="actions"><a class="button secondary" href="${fresh?'#deals':'#deal/'+d.id}">Отмена</a><button class="button primary" type="submit">Сохранить</button></div><div id="form-errors" class="deal-form-alert" role="alert"></div></div></header><section class="card"><div class="card-header divider"><h2>Основная информация о сделке</h2><span class="muted">Обязательные поля отмечены *</span></div><div class="fields">${info('Номер сделки',d.id)}${field('Контрагент','counterpartyId',d.counterpartyId,'text',true,refs('counterparties',d.counterpartyId))}${info('Статус сделки',d.status)}${field('Тип сделки','typeId',d.typeId,'text',true,refs('types',d.typeId))}${field('Направление сделки','directionId',d.directionId,'text',true,refs('directions',d.directionId))}${field('Сумма сделки','amount',d.amount,'number',true)}${field('Процентная ставка, %','rate',d.rate,'number',true)}${field('Валюта','currencyId',d.currencyId,'text',true,refs('currencies',d.currencyId))}</div><h3 class="divider" style="margin-top:28px">Даты сделки</h3><div class="fields">${field('Дата заключения','start',d.start,'date',true)}${info('Дата регистрации',date(d.registered))}${field('Дата закрытия','end',d.end,'date')}</div></section><div class="notice">Проверьте последовательность дат перед сохранением: заключение → регистрация → закрытие.</div>${!fresh?`<div class="detail-grid"><section class="card"><h2>Связанный тикет</h2><p>${esc(d.ticket||'Не сформирован')}</p>${d.approval?badge(d.approval):''}</section><section class="card"><h2>Связанные платежи</h2>${d.payments.map(p=>`<p>${esc(p.id)} · ${money(p.amount)} ${esc(p.currency)} · ${esc(p.status)}</p>`).join('')||'<p class="muted">Платежей пока нет</p>'}<p class="muted">Платежи доступны из карточки сделки</p></section></div>`:''}</form>`;}
function currentDeal(){return db.deals.find(d=>d.id===decodeURIComponent(location.hash.split('/')[1]||''));}
function render(){ $('#profile-name').textContent=user?user.name:'';$('#profile-role').textContent=user?({dealer:'Дилер',middle:'Позиционер',admin:'Администратор'}[user.role]):'';$('#logout').hidden=!user;if(!user){$('#app').innerHTML=loginView();return;}const route=location.hash.slice(1).split('/')[0]||'deals';document.querySelectorAll('[data-nav]').forEach(a=>{const active=a.dataset.nav===(['deal','edit','new'].includes(route)?'deals':route);a.classList.toggle('active',active);if(active)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});let html;if(route==='directories')html=directoriesView();else if(route==='operations')html=operationsView();else if(route==='new')html=role==='dealer'?editView():'<h1>Недостаточно прав</h1>';else if(route==='deal'||route==='edit'){const d=currentDeal();html=d?(route==='deal'?detailView(d):(role==='dealer'&&d.creatorId===user.id&&['Черновик','Внимание'].includes(d.status)?editView(d):'<h1>Редактирование недоступно</h1><p><a href="#deal/'+esc(d.id)+'">Вернуться к сделке</a></p>')):'<h1>Сделка не найдена</h1><p><a href="#deals">Вернуться к сделкам</a></p>';}else html=dealsView();$('#app').innerHTML=html;}
function resetFilters(){filters={q:'',status:'',type:'',direction:'',period:'',user:''};page=1;}
window.addEventListener('hashchange',()=>{resetFilters();render();window.scrollTo(0,0);});
$('#app').addEventListener('input',e=>{if(!e.target.dataset.filter)return;const key=e.target.dataset.filter;const pos=e.target.selectionStart;filters[key]=e.target.value;page=1;render();const el=document.querySelector(`[data-filter="${key}"]`);el.focus();if(pos!==null&&el.type==='text')el.setSelectionRange(pos,pos);});
function openModal(title,body,footer=button('Понятно','close',true)){const modal=$('#modal');modal.innerHTML=`<div class="modal-header"><h2 id="modal-title">${title}</h2><button class="close" aria-label="Закрыть окно" data-action="close">×</button></div>${body}<div class="modal-footer">${footer}</div>`;modal.showModal();}
function denied(record=''){openModal('<span class="warning-icon">!</span>Недостаточно прав',`<p>У вас нет разрешения на выполнение этого действия.</p>${record?`<p class="muted">Запись: ${esc(record)}</p>`:''}<p class="muted">Для изменения данных обратитесь к администратору или пользователю с соответствующими правами.</p>`);}
function directoryModal(id){const record=db.directories[tab].find(x=>x.id===id);if(role!=='admin')return denied(record?.name);openModal(record?'Редактирование записи':'Добавить запись',`<form id="record-form" data-id="${esc(id||'')}"><div class="fields">${field('Наименование','name',record?.name,'text',true)}${field(tab==='counterparties'?'ИНН':'Код','code',record?.code,'text',true)}${field('Тип','type',record?.type,'text',true)}${field('Статус','status',record?.status||'Активен','text',true,['Активен','Архивный','На проверке'])}</div></form>`,`${button('Отмена','close')}<button class="button primary" type="submit" form="record-form">Сохранить</button>`);}
function exportCSV(deals){const cells=[['Номер сделки','Контрагент','Тип','Направление','Сумма','Валюта','Ставка, %','Заключена','Регистрация','Закрытие','Статус'],...deals.map(d=>[d.id,d.name,d.type,d.direction,d.amount,d.currency,d.rate,date(d.start),date(d.registered),date(d.end),d.status])];const content='\uFEFF'+cells.map(r=>r.map(v=>'"'+String(v).replace(/^[=+@-]/,"'$&").replace(/"/g,'""')+'"').join(';')).join('\r\n');const url=URL.createObjectURL(new Blob([content],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=`MM-Deals-${today()}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);toast(`Отчёт выгружен. Сделок: ${deals.length}`);}
async function perform(action){const d=currentDeal();switch(action){
 case 'retry':await initialize();break;
 case 'logout':await api('/auth/logout','POST',{});user=null;db={deals:[],directories:{counterparties:[],types:[],directions:[],currencies:[],users:[]},operations:[]};$('#modal').close();await initialize();break;
 case 'close':$('#modal').close();break;
 case 'new':if(role!=='dealer')return denied();location.hash='new';break;
 case 'edit':if(role!=='dealer'||d.creatorId!==user.id)return denied(d.name);if(!['Черновик','Внимание'].includes(d.status))return toast('Редактирование доступно для черновика или сделки на доработке.');location.hash='edit/'+d.id;break;
 case 'sort':sortAsc=!sortAsc;render();break;
 case 'export':exportCSV(filteredDeals());break;
 case 'export-one':exportCSV([d]);break;
 case 'directory-new':directoryModal();break;
 case 'submit':case 'approve':await api('/deals/'+d.id+'/'+action,'POST',{version:d.version});await refresh();render();toast(action==='submit'?'Сделка передана на проверку':'Сделка подтверждена');break;
 case 'reject':if(role!=='middle')return denied(d.name);openModal('Возврат на доработку','<form id="reject-form"><label for="reason">Причина возврата *</label><textarea id="reason" name="reason" required maxlength="500"></textarea></form>',`${button('Отмена','close')}<button class="button primary" type="submit" form="reject-form">Вернуть на доработку</button>`);break;
 case 'payment':if(role!=='dealer'||d.creatorId!==user.id)return denied(d.name);if(!['Черновик','Внимание'].includes(d.status))return toast('Платежи можно добавить до передачи на проверку.');openModal('Создать платёж',`<form id="payment-form"><div class="fields">${field('Дата','date',today(),'date',true)}${field('Сумма','amount','','number',true)}${field('Счёт НОСТРО','account','','text',true)}${field('Направление','direction','Исходящий','text',true,['Исходящий','Входящий'])}</div><p class="muted">Валюта: ${esc(d.currency)}. Платёж сохраняется в БД; отправка в НОСТРО пока не подключена.</p></form>`,`${button('Отмена','close')}<button class="button primary" form="payment-form" type="submit">Создать платёж</button>`);$('#f-account').pattern='[0-9]{20}';$('#f-account').title='Введите 20 цифр номера счета';break;
}}
async function actionSafely(action){if(busy)return;busy=true;try{await perform(action);}catch(error){toast(error.message);}finally{busy=false;}}
document.addEventListener('click',e=>{const action=e.target.closest('[data-action]');if(action){actionSafely(action.dataset.action);return;}const pageButton=e.target.closest('[data-page]');if(pageButton){page=Number(pageButton.dataset.page);render();}const tabButton=e.target.closest('[data-tab]');if(tabButton){tab=tabButton.dataset.tab;resetFilters();render();}const record=e.target.closest('[data-edit-record]');if(record)directoryModal(record.dataset.editRecord);});
function formErrors(form,error){
 let box=form.querySelector('[role="alert"]');
 if(!box){
  box=document.createElement('p');
  box.setAttribute('role','alert');
  box.className='error-banner';
  form.prepend(box);
 }
 const invalidLabels=[];
 for(const [key,message] of Object.entries(error.fields||{})){
  const input=form.elements.namedItem(key);
  if(!input)continue;
  const hint=form.querySelector('#err-'+key);
  if(!hint)continue;
  hint.textContent=message;
  input.setAttribute('aria-invalid','true');
  input.setAttribute('aria-describedby',hint.id);
  invalidLabels.push(input.labels[0].textContent.replace(/\s*\*$/,''));
 }
 if(form.id==='deal-form'){
  let message=error.message;
  if(invalidLabels.length===1)message='Исправьте ошибку в поле «'+invalidLabels[0]+'»';
  if(invalidLabels.length>1)message='Исправьте ошибки в отмеченных полях';
  if(!error.status)message='Не удалось получить ответ сервера';
  const hint=error.status===422||error.status===409
   ? 'Изменения не сохранены'
   : 'Проверьте реестр перед повторным сохранением';
  box.innerHTML=`<span class="deal-form-alert-icon" aria-hidden="true">!</span>
    <div><strong>Не удалось сохранить изменения</strong>
    <p>${esc(message)}</p><p class="deal-form-alert-hint">${hint}</p></div>`;
 }else{
  box.textContent=error.message;
 }
 box.scrollIntoView({block:'nearest'});
}
document.addEventListener('submit',async e=>{
 const form=e.target;if(!['login-form','deal-form','record-form','payment-form','reject-form'].includes(form.id))return;e.preventDefault();if(busy)return;
 busy=true;const buttons=[...document.querySelectorAll('button[type="submit"]')];buttons.forEach(b=>b.disabled=true);
 const data=Object.fromEntries(new FormData(form));const d=currentDeal();
 const summary=form.querySelector('#form-errors');
 if(summary)summary.textContent='';
 form.querySelectorAll('[aria-invalid]').forEach(el=>{
  el.removeAttribute('aria-invalid');
  el.removeAttribute('aria-describedby');
 });
 form.querySelectorAll('.field-error').forEach(el=>el.textContent='');
 try{
  if(form.id==='login-form'){const auth=await api('/auth/login','POST',data);csrf=auth.csrf;user=auth.user;await refresh();render();return;}
  if(form.id==='deal-form'){
   clearTimeout(toast.timer);
   $('#toast').classList.remove('visible');
   for(const key of ['counterpartyId','typeId','directionId','currencyId'])data[key]=Number(data[key]);
   if(d)data.version=d.version;
   const result=await api(d?'/deals/'+d.id:'/deals',d?'PUT':'POST',data);
   try{
    await refresh();
   }catch{
    // Saving succeeded even if the subsequent registry load failed.
    db.deals=[...db.deals.filter(deal=>deal.id!==result.id),result];
   }
   location.hash='deal/'+result.id;render();toast('Сделка сохранена');
  }
  if(form.id==='record-form'){await api('/directories/'+tab+(form.dataset.id?'/'+form.dataset.id:''),form.dataset.id?'PUT':'POST',data);await refresh();$('#modal').close();render();toast('Запись сохранена');}
  if(form.id==='payment-form'||form.id==='reject-form'){
   data.version=d.version;await api('/deals/'+d.id+(form.id==='payment-form'?'/payments':'/reject'),'POST',data);await refresh();$('#modal').close();render();toast(form.id==='payment-form'?'Платёж сохранён':'Сделка возвращена на доработку');
  }
 }catch(error){formErrors(form,error);}finally{busy=false;buttons.forEach(b=>b.disabled=false);}
});
const startup = initialize();
