"""Prepare sequential and standalone PMI runs in dedicated local databases."""

import argparse
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import count
from secrets import token_hex

from dotenv import dotenv_values, load_dotenv
from flask_migrate import upgrade
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from werkzeug.security import generate_password_hash

from . import create_app
from .api import deal_json
from .models import Counterparty, Currency, Deal, DealType, Direction, Operation, Ticket, User, db


DEMO_DB = 'mm_deals_pmi'
SEQUENCE_DB = 'mm_deals_pmi_sequence'
DEMO_MARKER = 'MM Deals local PMI fixtures'
DEMO_LOCK = 1835893105


@dataclass(frozen=True)
class Account:
    username: str
    password: str
    role: str = 'dealer'


@dataclass(frozen=True)
class Case:
    account: Account
    route: str = '#deals'
    deals: int = 0
    others: tuple[Account, ...] = ()


EDSGER = Account('edsger', 'dijkstra')
REVIEWER = Account('donald', 'knuth', 'middle')
ADMIN = Account('alan', 'perlis', 'admin')
HISTORY_READER = Account('john', 'mccarthy')
SEQUENCE = Case(EDSGER, others=(REVIEWER, ADMIN, HISTORY_READER))
CASES = {
    'T-001': Case(EDSGER),
    'T-002': Case(Account('tony', 'hoare'), deals=1),
    'T-003': Case(Account('niklaus', 'wirth'), deals=2),
    'T-004': Case(Account('robert', 'floyd'), '#edit/SD-001', 1),
    'T-005': Case(Account('dana', 'scott'), '#edit/SD-001', 1),
    'T-006': Case(Account('donald', 'knuth'), '#edit/SD-001', 1),
    'T-007': Case(REVIEWER, '#deal/SD-001', 1, (EDSGER,)),
    'T-008': Case(Account('john', 'backus'), deals=2),
    'T-009': Case(ADMIN, '#directories', others=(REVIEWER,)),
    'T-010': Case(HISTORY_READER, '#operations'),
    'T-101': Case(Account('maurice', 'wilkes')),
    'T-102': Case(Account('leslie', 'lamport', 'middle'), deals=1, others=(EDSGER,)),
    'T-103': Case(Account('barbara', 'liskov'), deals=1),
}


def demo_url(*, create, sequence=False):
    load_dotenv()
    url = make_url(os.getenv('DATABASE_URL') or dotenv_values('.env.example')['DATABASE_URL'])
    if url.get_backend_name() != 'postgresql' or url.host not in ('127.0.0.1', 'localhost'):
        raise SystemExit('Для ПМИ нужен локальный PostgreSQL из compose.yaml.')

    name = SEQUENCE_DB if sequence else DEMO_DB
    maint = create_engine(url.set(database='postgres'), isolation_level='AUTOCOMMIT', poolclass=NullPool)
    with maint.connect() as conn:
        conn.execute(text('SELECT pg_advisory_lock(:lock)'), {'lock': DEMO_LOCK})
        database = conn.execute(text(
            "SELECT shobj_description(oid, 'pg_database') AS marker "
            'FROM pg_database WHERE datname = :name'
        ), {'name': name}).first()
        if database is None and create:
            conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
            conn.exec_driver_sql(f"""COMMENT ON DATABASE "{name}" IS '{DEMO_MARKER}'""")
        elif database is None or database.marker != DEMO_MARKER:
            raise SystemExit(f'База {name} отсутствует или не принадлежит стенду ПМИ.')
    return url.set(database=name)


def next_deal_number():
    # Serialize selection and insertion, including when a test case is being prepared.
    db.session.execute(text('SELECT pg_advisory_xact_lock(:lock)'), {'lock': DEMO_LOCK})
    used = set(db.session.scalars(select(Deal.number)))
    for index in count(1):
        number = f'SD-{index:03d}'
        if number not in used:
            return number


def prepare_case(case_id, *, reset=True):
    sequence = case_id == 'sequence'
    case = SEQUENCE if sequence else CASES[case_id]
    database, marker = db.session.execute(text(
        "SELECT datname, shobj_description(oid, 'pg_database') "
        'FROM pg_database WHERE datname = current_database()'
    )).one()
    target = SEQUENCE_DB if sequence else DEMO_DB
    if (database, marker) != (target, DEMO_MARKER):
        raise SystemExit('Подготовка кейса возможна только в базе ПМИ.')

    db.session.execute(text('SELECT pg_advisory_xact_lock(:lock)'), {'lock': DEMO_LOCK})
    if not reset and db.session.scalar(select(User.id).limit(1)) is not None:
        return
    # Keep sequences advancing so cookies from the previous case cannot name new users.
    for table in reversed(db.metadata.sorted_tables):
        db.session.execute(table.delete())

    users = {}
    for account in (case.account, *case.others):
        user = User(username=account.username, name=account.username, role=account.role,
                    password_hash=generate_password_hash(account.password))
        users[account.username] = user
        db.session.add(user)

    initial = Counterparty(name='CA-000', code='1000000000', type='Кредитная организация')
    valid = Counterparty(name='CA-001', code='1000000001', type='Кредитная организация')
    kind = DealType(name='Срочный', code='TERM', type='Тип сделки')
    direction = Direction(name='Привлечение', code='BORROW', type='Направление')
    currency = Currency(name='Российский рубль', code='RUB', type='Валюта')
    db.session.add_all([initial, valid, kind, direction, currency])
    if not sequence and case_id != 'T-004':
        db.session.add(Counterparty(name='CA-002', code='1000000002', type='Кредитная организация'))
    if sequence or case_id == 'T-009':
        db.session.add(Counterparty(name='SP-001', code='1000000003', type='Кредитная организация',
                                    status='Архивный'))

    today = date.today()
    owner = users[EDSGER.username] if case_id in ('T-007', 'T-102') else users[case.account.username]
    deal_numbers = (2,) if sequence else range(1, case.deals + 1)
    deals = [
        Deal(number=f'SD-{index:03d}', creator=owner, counterparty=initial, deal_type=kind,
             direction=direction, currency=currency, amount=Decimal('50000'), rate=Decimal('12.5'),
             start=today-timedelta(days=1), end=today+timedelta(days=30))
        for index in deal_numbers
    ]
    db.session.add_all(deals)
    if case_id == 'T-007':
        deal = deals[0]
        db.session.flush()
        db.session.add(Ticket(deal=deal, snapshot=deal_json(deal), status='На согласовании'))
        deal.status = 'На проверке'
    if sequence or case_id == 'T-010':
        db.session.flush()
        operator = users[HISTORY_READER.username]
        for number, day in [('OP-001', datetime(2026, 11, 30, 12, tzinfo=timezone.utc)),
                            ('OP-002', datetime(2026, 12, 1, 12, tzinfo=timezone.utc))]:
            db.session.add(Operation(user_id=operator.id, object=number, at=day, type='Создание сделки',
                                     description='Контрольная операция ПМИ'))
    db.session.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('serve', 'prepare'))
    parser.add_argument('case', choices=('sequence', 'reset', *CASES))
    args = parser.parse_args()
    serving = args.action == 'serve'
    sequence = args.case in ('sequence', 'reset')
    if sequence and not serving:
        parser.error('Для последовательного прогона используйте ./deploy.sh demo или ./deploy.sh demo reset.')
    app = create_app({
        'SQLALCHEMY_DATABASE_URI': demo_url(create=serving, sequence=sequence),
        'SESSION_COOKIE_NAME': 'mm_deals_pmi_sequence' if sequence else 'mm_deals_pmi_session',
        'SESSION_COOKIE_SECURE': False,
        'DEAL_NUMBER_FACTORY': next_deal_number,
    })
    with app.app_context():
        if serving:
            upgrade()
        prepare_case('sequence' if sequence else args.case, reset=args.case != 'sequence')

    case = SEQUENCE if sequence else CASES[args.case]
    name = 'Последовательный прогон T-001–T-010' if sequence else args.case
    print(f'{name}: http://127.0.0.1:5000/?pmi={args.case}&run={token_hex(4)}{case.route}', flush=True)
    for account in (case.account, *case.others):
        print(f'{account.role}: {account.username} / {account.password}', flush=True)
    if serving:
        app.run(host='127.0.0.1', port=5000, use_reloader=False)
    else:
        print('Откройте указанный адрес и войдите для нового кейса.')


if __name__ == '__main__':
    main()
