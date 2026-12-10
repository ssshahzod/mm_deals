import hmac
import re
import secrets
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request, session
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from .models import (db, User, Counterparty, DealType, Direction, Currency,
                     Deal, Ticket, Payment, Operation, now)

api = Blueprint('api', __name__)
ROLES = {'dealer': 'Дилер', 'middle': 'Позиционер', 'admin': 'Администратор'}
REFERENCES = {'counterparties': Counterparty, 'types': DealType,
              'directions': Direction, 'currencies': Currency}
EDITABLE = {'Черновик', 'Внимание'}


class ApiError(Exception):
    def __init__(self, message, status=400, fields=None):
        self.message, self.status, self.fields = message, status, fields or {}


def fail(message, field=None, status=422):
    raise ApiError(message, status, {field: message} if field else {})


def payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError('Ожидается JSON-объект.')
    return data


def text(data, key, maximum=200, required=True):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value.strip()) > maximum:
        fail(f'Поле должно быть строкой длиной до {maximum} символов.', key)
    value = value.strip()
    if required and not value:
        fail('Заполните обязательное поле.', key)
    return value


def decimal_value(data, key, scale, positive=True):
    try:
        value = Decimal(str(data.get(key, '')))
        if not value.is_finite():
            raise InvalidOperation
        bound = Decimal('1e18') if key == 'amount' else Decimal('1000')
        if value < 0 or (positive and value == 0) or value >= bound:
            raise InvalidOperation
        if value != value.quantize(Decimal(10) ** -scale):
            fail(f'Допустимо не более {scale} знаков после запятой.', key)
        return value
    except (InvalidOperation, ValueError):
        fail('Укажите допустимое положительное число.' if positive else 'Укажите ставку от 0 до 999,999999.', key)


def date_value(data, key, required=False):
    value = data.get(key)
    if value in (None, '') and not required:
        return None
    try:
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        fail('Укажите дату в формате YYYY-MM-DD.', key)


def iso(value):
    return value.isoformat() if value else ''


def public_user(user):
    return {'id': user.id, 'username': user.username, 'name': user.name, 'role': user.role}


def reference_json(record):
    if isinstance(record, User):
        return {'id': str(record.id), 'name': record.name, 'code': record.username,
                'type': ROLES[record.role], 'status': record.status, 'updated': iso(record.updated)}
    return {'id': str(record.id), 'name': record.name, 'code': record.code,
            'type': record.type, 'status': record.status, 'updated': iso(record.updated)}


def payment_json(payment):
    return {'id': payment.number, 'date': iso(payment.date), 'amount': str(payment.amount),
            'currency': payment.currency.code, 'account': payment.account,
            'direction': payment.direction, 'status': payment.status}


def deal_json(deal):
    ticket = deal.ticket
    return {
        'id': deal.number, 'version': deal.version, 'creatorId': deal.creator_id,
        'creatorName': deal.creator.name, 'verifierName': deal.verifier.name if deal.verifier else '',
        'counterpartyId': deal.counterparty_id, 'typeId': deal.type_id,
        'directionId': deal.direction_id, 'currencyId': deal.currency_id,
        'name': deal.counterparty.name, 'type': deal.deal_type.name,
        'direction': deal.direction.name, 'currency': deal.currency.code,
        'amount': str(deal.amount), 'rate': str(deal.rate),
        'start': iso(deal.start), 'registered': iso(deal.registered), 'end': iso(deal.end),
        'status': deal.status, 'ticket': ticket.number if ticket else '',
        'ticketDate': iso(ticket.created_at) if ticket else '',
        'approval': ticket.status if ticket else '',
        'confirmed': f'{iso(ticket.confirmed_at)} · {ticket.signer.name}' if ticket and ticket.confirmed_at and ticket.signer else '',
        'rejectionReason': ticket.rejection_reason if ticket else '',
        'payments': [payment_json(p) for p in deal.payments],
    }


def operation_json(op):
    return {'id': op.id, 'at': iso(op.at), 'user': op.user.name,
            'type': op.type, 'object': op.object, 'description': op.description,
            'before': op.before, 'after': op.after}


def audit(kind, obj, description, deal=None, before=None, after=None):
    db.session.add(Operation(user_id=g.user.id, deal_id=deal.id if deal else None,
                             type=kind, object=obj, description=description,
                             before=before, after=after))


def require_roles(*roles):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if g.user.role not in roles:
                raise ApiError('Недостаточно прав.', 403)
            return fn(*args, **kwargs)
        return wrapped
    return decorate


@api.before_request
def protect():
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        expected = session.get('csrf', '')
        actual = request.headers.get('X-CSRF-Token', '')
        if not expected or not hmac.compare_digest(expected, actual):
            raise ApiError('Сессия устарела. Обновите страницу.', 403)
    if request.endpoint in ('api.auth_session', 'api.login'):
        return
    g.user = db.session.get(User, session.get('user_id')) if session.get('user_id') else None
    if not g.user or g.user.status != 'Активен':
        raise ApiError('Необходимо войти в систему.', 401)


@api.get('/auth/session')
def auth_session():
    session.setdefault('csrf', secrets.token_urlsafe(32))
    user = db.session.get(User, session.get('user_id')) if session.get('user_id') else None
    return jsonify(user=public_user(user) if user and user.status == 'Активен' else None, csrf=session['csrf'])


# A dummy hash keeps nonexistent-user authentication on the same expensive path.
DUMMY_HASH = generate_password_hash(secrets.token_urlsafe(32))


@api.post('/auth/login')
def login():
    data = payload()
    username, password = text(data, 'username', 80), text(data, 'password', 256)
    user = db.session.scalar(select(User).where(User.username == username))
    valid = check_password_hash(user.password_hash if user else DUMMY_HASH, password)
    if not valid or not user or user.status != 'Активен':
        raise ApiError('Неверный логин или пароль.', 401)
    session.clear()
    session.update(user_id=user.id, csrf=secrets.token_urlsafe(32))
    session.permanent = True
    g.user = user
    audit('Вход в систему', f'USER-{user.id}', 'Успешный вход')
    db.session.commit()
    return jsonify(user=public_user(user), csrf=session['csrf'])


@api.post('/auth/logout')
def logout():
    session.clear()
    return jsonify(ok=True)


@api.get('/bootstrap')
def bootstrap():
    directories = {key: [reference_json(x) for x in db.session.scalars(select(model).order_by(model.id))]
                   for key, model in REFERENCES.items()}
    directories['users'] = [reference_json(x) for x in db.session.scalars(select(User).order_by(User.id))] if g.user.role == 'admin' else []
    # Dealers see their actions; reviewers/admins can inspect the full workflow log.
    operations = select(Operation).order_by(Operation.at.desc(), Operation.id.desc())
    if g.user.role == 'dealer':
        operations = operations.where(Operation.user_id == g.user.id)
    return jsonify(deals=[deal_json(d) for d in db.session.scalars(select(Deal).order_by(Deal.id))],
                   directories=directories,
                   operations=[operation_json(o) for o in db.session.scalars(operations)], user=public_user(g.user))


def get_deal(number, data=None):
    query = select(Deal).where(Deal.number == number)
    if data is not None:
        query = query.with_for_update()
    deal = db.session.scalar(query)
    if not deal:
        raise ApiError('Сделка не найдена.', 404)
    if data is not None and (type(data.get('version')) is not int or data['version'] != deal.version):
        raise ApiError('Сделка изменена другим пользователем. Обновите данные перед повторной попыткой.', 409)
    return deal


def require_owner(deal):
    if deal.creator_id != g.user.id:
        raise ApiError('Изменять сделку может только её создатель.', 403)


def require_editable(deal):
    require_owner(deal)
    if deal.status not in EDITABLE:
        raise ApiError('Изменения допустимы только для черновика или сделки, возвращённой на доработку.', 409)


def active_reference(model, data, key):
    value = data.get(key)
    if type(value) is not int:
        fail('Выберите значение из справочника.', key)
    record = db.session.get(model, value)
    if not record or record.status != 'Активен':
        fail('Значение справочника отсутствует или неактивно.', key)
    return record


def apply_deal(deal, data):
    deal.counterparty = active_reference(Counterparty, data, 'counterpartyId')
    deal.deal_type = active_reference(DealType, data, 'typeId')
    deal.direction = active_reference(Direction, data, 'directionId')
    currency = active_reference(Currency, data, 'currencyId')
    if deal.payments and currency.id != deal.currency_id:
        fail('Нельзя изменить валюту сделки с платежами.', 'currencyId')
    deal.currency = currency
    deal.amount = decimal_value(data, 'amount', 2)
    deal.rate = decimal_value(data, 'rate', 6, positive=False)
    deal.start = date_value(data, 'start', True)
    # Registration belongs to confirmation, not to arbitrary client edits.
    if data.get('registered', '') not in ('', iso(deal.registered)):
        fail('Дата регистрации назначается при подтверждении тикета.', 'registered')
    deal.end = date_value(data, 'end')
    if deal.start > date.today():
        fail('Дата заключения не может быть в будущем.', 'start')
    if deal.registered and deal.registered < deal.start:
        fail('Дата заключения не может быть позже регистрации.', 'start')
    if deal.end and deal.end < (deal.registered or deal.start):
        fail('Дата закрытия не может быть раньше регистрации или заключения.', 'end')
    if any(p.date < deal.start for p in deal.payments):
        fail('Дата заключения не может быть позже существующих платежей.', 'start')


@api.get('/deals/<number>')
def read_deal(number):
    return jsonify(deal_json(get_deal(number)))


@api.post('/deals')
@require_roles('dealer')
def create_deal():
    data = payload()
    deal = Deal(creator=g.user, status='Черновик')
    with db.session.no_autoflush:
        apply_deal(deal, data)
    number_factory = current_app.config.get('DEAL_NUMBER_FACTORY')
    if number_factory is not None:
        deal.number = number_factory()
    db.session.add(deal)
    db.session.flush()
    result = deal_json(deal)
    audit('Создание сделки', deal.number, f'Создана сделка с {deal.counterparty.name}', deal, after=result)
    db.session.commit()
    return jsonify(result), 201


@api.put('/deals/<number>')
@require_roles('dealer')
def edit_deal(number):
    data = payload()
    deal = get_deal(number, data)
    require_editable(deal)
    before = deal_json(deal)
    with db.session.no_autoflush:
        apply_deal(deal, data)
    if deal.ticket:
        deal.ticket.status = 'Требует проверки'
        deal.ticket.signer = None
        deal.ticket.confirmed_at = None
    deal.status = 'Черновик'
    deal.updated_at = now()
    db.session.flush()
    result = deal_json(deal)
    audit('Редактирование сделки', deal.number, 'Обновлены параметры сделки', deal, before, result)
    db.session.commit()
    return jsonify(result)


@api.post('/deals/<number>/payments')
@require_roles('dealer')
def create_payment(number):
    data = payload()
    deal = get_deal(number, data)
    require_editable(deal)
    account = text(data, 'account', 20)
    if not re.fullmatch(r'[0-9]{20}', account):
        fail('Счёт НОСТРО должен содержать 20 цифр.', 'account')
    direction = text(data, 'direction', 20)
    if direction not in ('Входящий', 'Исходящий'):
        fail('Некорректное направление платежа.', 'direction')
    payment_date = date_value(data, 'date', True)
    if payment_date < deal.start:
        fail('Платёж не может быть раньше заключения сделки.', 'date')
    payment = Payment(deal=deal, currency=deal.currency, date=payment_date,
                      amount=decimal_value(data, 'amount', 2), account=account,
                      direction=direction, status='Черновик')
    db.session.add(payment)
    deal.updated_at = now()
    db.session.flush()
    result = payment_json(payment)
    audit('Создание платежа', deal.number, f'Создан платеж {payment.number}', deal, after=result)
    db.session.commit()
    return jsonify(result), 201


@api.post('/deals/<number>/submit')
@require_roles('dealer')
def submit_deal(number):
    deal = get_deal(number, payload())
    require_editable(deal)
    for ref in (deal.counterparty, deal.currency, deal.deal_type, deal.direction):
        if ref.status != 'Активен':
            fail('Сделка содержит неактивные справочные значения.')
    if deal.end and deal.end < date.today():
        fail('Срок сделки истёк. Уточните дату закрытия перед проверкой.', 'end')
    before = deal_json(deal)
    ticket = deal.ticket or Ticket(deal=deal)
    ticket.status = 'На согласовании'
    ticket.signer = None
    ticket.confirmed_at = None
    ticket.rejection_reason = ''
    ticket.snapshot = before
    db.session.add(ticket)
    deal.status = 'На проверке'
    deal.verifier = None
    db.session.flush()
    result = deal_json(deal)
    audit('Передача на проверку', deal.number, f'Сделка передана на проверку. Тикет {ticket.number}', deal, before, result)
    db.session.commit()
    return jsonify(result)


@api.post('/deals/<number>/<action>')
@require_roles('middle')
def review_deal(number, action):
    if action not in ('approve', 'reject'):
        raise ApiError('Действие не найдено.', 404)
    data = payload()
    deal = get_deal(number, data)
    if deal.creator_id == g.user.id:
        raise ApiError('Нельзя проверять собственную сделку.', 403)
    if deal.status != 'На проверке' or not deal.ticket or deal.ticket.status != 'На согласовании':
        raise ApiError('Сделка не ожидает проверки.', 409)
    before = deal_json(deal)
    ticket = deal.ticket
    deal.verifier = g.user
    if action == 'approve':
        if any(ref.status != 'Активен' for ref in (deal.counterparty, deal.currency, deal.deal_type, deal.direction)):
            fail('Справочные значения стали неактивны. Верните сделку на доработку.')
        if deal.end and deal.end < date.today():
            fail('Срок сделки истёк. Верните её на доработку.')
        deal.registered = date.today()
        deal.status = 'Активна'
        ticket.status = 'Подтвержден'
        ticket.signer = g.user
        ticket.confirmed_at = now()
        ticket.rejection_reason = ''
        kind, description = 'Подтверждение сделки', f'Сделка подтверждена. Тикет {ticket.number}'
    else:
        reason = text(data, 'reason', 500)
        deal.status = 'Внимание'
        ticket.status = 'Отклонен'
        ticket.signer = None
        ticket.confirmed_at = None
        ticket.rejection_reason = reason
        kind, description = 'Возврат на доработку', reason
    db.session.flush()
    result = deal_json(deal)
    audit(kind, deal.number, description, deal, before, result)
    db.session.commit()
    return jsonify(result)


@api.route('/directories/<kind>', methods=['POST'])
@api.route('/directories/<kind>/<int:record_id>', methods=['PUT'])
@require_roles('admin')
def write_directory(kind, record_id=None):
    model = REFERENCES.get(kind)
    if not model:
        raise ApiError('Этот справочник изменяется через команды администратора.', 404)
    record = db.session.get(model, record_id) if record_id else model()
    if record_id and not record:
        raise ApiError('Запись не найдена.', 404)
    before = reference_json(record) if record_id else None
    data = payload()
    name, code = text(data, 'name'), text(data, 'code', 80)
    status, ref_type = text(data, 'status', 30), text(data, 'type', 100)
    if status not in ('Активен', 'Архивный', 'На проверке'):
        fail('Неизвестный статус.', 'status')
    if kind == 'counterparties' and not re.fullmatch(r'\d{10}(\d{2})?', code):
        fail('ИНН должен содержать 10 или 12 цифр.', 'code')
    if kind == 'currencies' and not re.fullmatch(r'[A-Z]{3}', code):
        fail('Код валюты должен содержать 3 заглавные латинские буквы.', 'code')
    record.name, record.code, record.type, record.status = name, code, ref_type, status
    record.updated = date.today()
    db.session.add(record)
    db.session.flush()
    result = reference_json(record)
    audit('Изменение справочника', f'{kind}:{record.id}', name, before=before, after=result)
    db.session.commit()
    return jsonify(result), 200 if record_id else 201
