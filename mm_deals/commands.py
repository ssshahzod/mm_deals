import os
from datetime import date, timedelta
from decimal import Decimal

import click
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from .models import db, User, Counterparty, DealType, Direction, Currency, Deal, Payment, Operation


def register_commands(app):
    @app.cli.command('create-user')
    @click.option('--username', prompt=True)
    @click.option('--name', prompt=True)
    @click.option('--role', type=click.Choice(['dealer', 'middle', 'admin']), prompt=True)
    @click.password_option(confirmation_prompt=True)
    def create_user(username, name, role, password):
        """Create an account. Password is prompted, never printed."""
        if not 1 <= len(username.strip()) <= 80 or not 1 <= len(name.strip()) <= 200:
            raise click.ClickException('Invalid username or name length.')
        if len(password) < 12 or len(password) > 256 or password != password.strip():
            raise click.ClickException('Use 12–256 characters without leading/trailing spaces.')
        if db.session.scalar(select(User).where(User.username == username.strip())):
            raise click.ClickException('Username already exists.')
        db.session.add(User(username=username.strip(), name=name.strip(), role=role,
                            password_hash=generate_password_hash(password)))
        db.session.commit()
        click.echo('User created.')

    @app.cli.command('seed-demo')
    def seed_demo():
        """Populate an empty database. Requires MM_DEMO_PASSWORD environment variable."""
        if db.session.scalar(select(User.id).limit(1)):
            raise click.ClickException('Database already contains users; no data was changed.')
        password = os.environ.get('MM_DEMO_PASSWORD', '')
        if not 12 <= len(password) <= 256 or password != password.strip():
            raise click.ClickException('Set MM_DEMO_PASSWORD to 12–256 characters without surrounding spaces.')
        users = [User(username=role, name=name, role=role, password_hash=generate_password_hash(password))
                 for role, name in [('dealer', 'Анна Смирнова'), ('middle', 'Елена Кузнецова'), ('admin', 'Администратор')]]
        db.session.add_all(users)
        currencies = [Currency(name=name, code=code, type='Валюта') for code, name in [('RUB', 'Российский рубль'), ('USD', 'Доллар США'), ('EUR', 'Евро'), ('CNY', 'Китайский юань')]]
        types = [DealType(name=name, code=code, type='Тип сделки') for code, name in [('CD', 'CD'), ('TERM', 'Срочный'), ('ON', 'Овернайт')]]
        directions = [Direction(name=name, code=code, type='Направление') for code, name in [('BORROW', 'Привлечение'), ('PLACE', 'Размещение')]]
        names = ['АО «Альфа-Банк»', 'ПАО «Сбербанк»', 'АО «ВТБ»']
        counterparties = [Counterparty(name=name, code=code, type='Кредитная организация') for name, code in zip(names, ['7728168971', '7707083893', '7702070139'])]
        db.session.add_all(currencies + types + directions + counterparties)
        db.session.flush()
        for i, counterparty in enumerate(counterparties):
            deal = Deal(number=f'SD-{184+i:06}', creator=users[0], counterparty=counterparty,
                        deal_type=types[i], direction=directions[i % 2], currency=currencies[0],
                        amount=Decimal([500000000, 750000000, 200000000][i]), rate=Decimal('12.5'),
                        start=date.today(), end=date.today()+timedelta(days=30), status='Черновик')
            db.session.add(deal)
            db.session.flush()
            db.session.add(Payment(deal=deal, currency=currencies[0], date=date.today(),
                                   amount=deal.amount, account='30111810300000000123', direction='Исходящий'))
            db.session.add(Operation(user_id=users[0].id, deal_id=deal.id, type='Создание сделки', object=deal.number, description='Начальные учебные данные'))
        db.session.commit()
        click.echo('Created demo references, deals and users: dealer, middle, admin. Password is the supplied MM_DEMO_PASSWORD.')
