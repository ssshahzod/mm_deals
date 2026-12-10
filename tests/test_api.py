"""Integration tests use a disposable schema in TEST_DATABASE_URL (PostgreSQL)."""
import os
from datetime import date, timedelta
from uuid import uuid4

import pytest
from flask_migrate import upgrade
from sqlalchemy import create_engine, text, select, func
from werkzeug.security import generate_password_hash

from mm_deals import create_app
from mm_deals.models import db, User, Operation, Deal, Payment, Counterparty, Currency, DealType, Direction


@pytest.fixture()
def app(request):
    url = os.environ.get('TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set TEST_DATABASE_URL to a PostgreSQL test database.')
    schema = 'mm_test_' + uuid4().hex
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA {schema}'))
    application = create_app({'TESTING': True, 'SECRET_KEY': 'integration-test-key',
                              'SQLALCHEMY_DATABASE_URI': url,
                              'SQLALCHEMY_ENGINE_OPTIONS': {'connect_args': {'options': f'-csearch_path={schema}'}}})
    with application.app_context():
        upgrade()
        if getattr(request, 'param', True):
            users = [User(username=role, role=role, name=role, password_hash=generate_password_hash('test-password-123'))
                     for role in ['dealer', 'middle', 'admin']]
            users.append(User(username='other', role='dealer', name='other', password_hash=generate_password_hash('test-password-123')))
            db.session.add_all(users + [Counterparty(name='Банк', code='7728168971', type='Банк'),
                                       Currency(name='Рубль', code='RUB', type='Валюта'),
                                       Currency(name='Доллар', code='USD', type='Валюта'),
                                       DealType(name='Срочный', code='TERM', type='Тип'),
                                       Direction(name='Размещение', code='PLACE', type='Направление')])
            db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()
    with engine.begin() as conn:
        conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
    engine.dispose()


class API:
    def __init__(self, app, role='dealer'):
        self.client = app.test_client()
        self.csrf = self.client.get('/api/auth/session').json['csrf']
        response = self.post('/auth/login', {'username': role, 'password': 'test-password-123'})
        assert response.status_code == 200
        self.csrf = response.json['csrf']

    def post(self, path, data):
        return self.client.post('/api'+path, json=data, headers={'X-CSRF-Token': self.csrf})

    def put(self, path, data):
        return self.client.put('/api'+path, json=data, headers={'X-CSRF-Token': self.csrf})

    def deal(self, number):
        return self.client.get('/api/deals/'+number).json

    def create(self, **changes):
        data = {'counterpartyId': 1, 'currencyId': 1, 'typeId': 1, 'directionId': 1,
                'amount': '500000000.01', 'rate': '12.123456', 'start': date.today().isoformat(),
                'end': (date.today()+timedelta(days=30)).isoformat()}
        data.update(changes)
        return self.post('/deals', data)

    def pay(self, deal, **changes):
        data = {'version': deal['version'], 'amount': '100.01', 'date': date.today().isoformat(),
                'account': '30111810300000000123', 'direction': 'Исходящий'}
        data.update(changes)
        return self.post('/deals/'+deal['id']+'/payments', data)


def test_auth_csrf_and_password_not_exposed(app):
    client = app.test_client()
    assert client.get('/api/bootstrap').status_code == 401
    assert client.post('/api/auth/login', json={}).status_code == 403
    csrf = client.get('/api/auth/session').json['csrf']
    assert client.post('/api/auth/login', json={'username': 'dealer', 'password': 'bad'}, headers={'X-CSRF-Token': csrf}).status_code == 401
    dealer = API(app)
    response = dealer.client.get('/api/bootstrap')
    assert response.status_code == 200
    assert response.json['directories']['users'] == []
    assert 'password' not in response.get_data(as_text=True)
    assert response.headers['Cache-Control'] == 'no-store'
    assert dealer.post('/auth/logout', {}).status_code == 200
    assert dealer.client.get('/api/bootstrap').status_code == 401


@pytest.mark.parametrize('with_payment', [False, True])
def test_deal_review_persists_and_audits(app, with_payment):
    dealer = API(app)
    response = dealer.create()
    assert response.status_code == 201
    deal = response.json
    assert deal['amount'] == '500000000.01'
    assert deal['rate'] == '12.123456'
    if with_payment:
        assert dealer.pay(deal).status_code == 201
        deal = dealer.deal(deal['id'])
    response = dealer.post('/deals/'+deal['id']+'/submit', {'version': deal['version']})
    assert response.status_code == 200
    deal = response.json
    assert deal['status'] == 'На проверке'
    assert dealer.post('/deals/'+deal['id']+'/approve', {'version': deal['version']}).status_code == 403
    middle = API(app, 'middle')
    response = middle.post('/deals/'+deal['id']+'/approve', {'version': deal['version']})
    assert response.status_code == 200
    assert response.json['approval'] == 'Подтвержден'
    assert response.json['registered'] == date.today().isoformat()
    assert middle.post('/deals/'+deal['id']+'/approve', {'version': response.json['version']}).status_code == 409
    # A new client/session reads persisted values from PostgreSQL.
    saved = API(app).deal(deal['id'])
    assert [payment['amount'] for payment in saved['payments']] == (['100.01'] if with_payment else [])
    assert saved['verifierName'] == 'middle'
    with app.app_context():
        op = db.session.scalar(select(Operation).where(Operation.type == 'Подтверждение сделки'))
        assert op.before['status'] == 'На проверке'
        assert op.after['status'] == 'Активна'
        record = db.session.scalar(select(Deal))
        assert [p['account'] for p in record.ticket.snapshot['payments']] == (
            ['30111810300000000123'] if with_payment else []
        )


@pytest.mark.parametrize('changes,field', [({'amount': '0'}, 'amount'), ({'amount': 'NaN'}, 'amount'),
    ({'amount': '1.001'}, 'amount'), ({'rate': '-1'}, 'rate'), ({'rate': 'Infinity'}, 'rate'),
    ({'end': '2000-01-01'}, 'end'), ({'start': 'wrong'}, 'start'),
    ({'counterpartyId': 999}, 'counterpartyId'), ({'registered': '2026-01-01'}, 'registered')])
def test_invalid_create_rolls_back(app, changes, field):
    dealer = API(app)
    response = dealer.create(**changes)
    assert response.status_code == 422
    assert field in response.json['fields']
    with app.app_context():
        assert db.session.scalar(select(func.count(Deal.id))) == 0
        assert db.session.scalar(select(func.count(Operation.id)).where(Operation.type == 'Создание сделки')) == 0


def test_roles_ownership_and_optimistic_version(app):
    dealer, other, middle = API(app), API(app, 'other'), API(app, 'middle')
    assert middle.create().status_code == 403
    deal = dealer.create().json
    assert other.put('/deals/'+deal['id'], deal).status_code == 403
    assert other.pay(deal).status_code == 403
    assert dealer.pay(deal).status_code == 201
    assert dealer.pay(deal).status_code == 409
    with app.app_context():
        assert db.session.scalar(select(func.count(Payment.id))) == 1
    stale = dealer.put('/deals/'+deal['id'], deal)
    assert stale.status_code == 409


def test_reject_edit_resubmit_and_freeze_pending(app):
    dealer, middle = API(app), API(app, 'middle')
    deal = dealer.create().json
    result = dealer.post('/deals/'+deal['id']+'/submit', {'version': deal['version']})
    assert result.status_code == 200
    deal = result.json
    assert dealer.put('/deals/'+deal['id'], deal).status_code == 409
    assert dealer.pay(deal).status_code == 409
    assert middle.post('/deals/'+deal['id']+'/reject', {'version': deal['version'], 'reason': ' '}).status_code == 422
    result = middle.post('/deals/'+deal['id']+'/reject', {'version': deal['version'], 'reason': 'Уточните ставку'})
    assert result.status_code == 200
    deal = result.json
    assert deal['rejectionReason'] == 'Уточните ставку'
    deal['rate'] = '10.5'
    result = dealer.put('/deals/'+deal['id'], deal)
    assert result.status_code == 200
    deal = result.json
    assert deal['approval'] == 'Требует проверки'
    assert middle.post('/deals/'+deal['id']+'/approve', {'version': deal['version']}).status_code == 409
    assert dealer.post('/deals/'+deal['id']+'/submit', {'version': deal['version']}).status_code == 200


def test_references_and_currency_consistency(app):
    dealer, admin = API(app), API(app, 'admin')
    entry = {'name': 'Другой банк', 'code': '1234567890', 'type': 'Банк', 'status': 'Активен'}
    assert dealer.post('/directories/counterparties', entry).status_code == 403
    assert admin.post('/directories/counterparties', entry).status_code == 201
    assert admin.post('/directories/counterparties', entry).status_code == 409
    deal = dealer.create().json
    assert dealer.pay(deal, account='A'*20).status_code == 422
    assert dealer.pay(deal).status_code == 201
    deal = dealer.deal(deal['id'])
    deal['currencyId'] = 2
    assert dealer.put('/deals/'+deal['id'], deal).status_code == 422
    entry.update(name='Банк', code='7728168971', status='Архивный')
    assert admin.put('/directories/counterparties/1', entry).status_code == 200
    assert dealer.post('/deals/'+deal['id']+'/submit', {'version': deal['version']}).status_code == 422
    assert dealer.create().status_code == 422


def test_disabled_account_and_self_approval(app):
    dealer = API(app)
    deal = dealer.create().json
    dealer.pay(deal)
    deal = dealer.deal(deal['id'])
    deal = dealer.post('/deals/'+deal['id']+'/submit', {'version': deal['version']}).json
    with app.app_context():
        user = db.session.scalar(select(User).where(User.username == 'dealer'))
        user.role = 'middle'
        db.session.commit()
    assert dealer.post('/deals/'+deal['id']+'/approve', {'version': deal['version']}).status_code == 403
    with app.app_context():
        user = db.session.scalar(select(User).where(User.username == 'dealer'))
        user.status = 'Архивный'
        db.session.commit()
    assert dealer.client.get('/api/bootstrap').status_code == 401


def test_pages_and_missing_resources(app):
    client = app.test_client()
    for path in ['/', '/static/app.js', '/static/app.css']:
        assert client.get(path).status_code == 200
    dealer = API(app)
    assert dealer.client.get('/api/deals/missing').status_code == 404
    assert dealer.post('/deals', []).status_code == 400


@pytest.mark.parametrize('app', [False], indirect=True)
def test_seed_and_create_user_cli(app, monkeypatch):
    monkeypatch.setenv('MM_DEMO_PASSWORD', 'test-password-123')
    runner = app.test_cli_runner()
    result = runner.invoke(args=['seed-demo'])
    assert result.exit_code == 0, result.output
    assert 'test-password-123' not in result.output
    assert len(API(app).client.get('/api/bootstrap').json['deals']) == 3
    result = runner.invoke(args=['seed-demo'])
    assert result.exit_code != 0
    result = runner.invoke(args=['create-user', '--username', 'newdealer', '--name', 'New dealer', '--role', 'dealer'],
                           input='test-password-123\ntest-password-123\n')
    assert result.exit_code == 0, result.output
    assert API(app, 'newdealer').client.get('/api/bootstrap').status_code == 200
