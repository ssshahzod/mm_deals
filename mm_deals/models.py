from datetime import date, datetime, timezone
from uuid import uuid4

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import CheckConstraint


db = SQLAlchemy()


def now():
    return datetime.now(timezone.utc)


def number(prefix):
    return f'{prefix}-{uuid4().hex[:12].upper()}'


class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(30), nullable=False, default='Активен')
    password_hash = db.Column(db.String(255), nullable=False)
    updated = db.Column(db.Date, nullable=False, default=date.today)
    __table_args__ = (
        CheckConstraint("role IN ('dealer', 'middle', 'admin')", name='valid_user_role'),
        CheckConstraint("status IN ('Активен', 'Архивный', 'На проверке')", name='valid_user_status'),
    )


class ReferenceMixin:
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, unique=True)
    code = db.Column(db.String(80), nullable=False, unique=True)
    type = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=False, default='')
    status = db.Column(db.String(30), nullable=False, default='Активен')
    updated = db.Column(db.Date, nullable=False, default=date.today)


class Counterparty(ReferenceMixin, db.Model):
    __tablename__ = 'counterparties'


class DealType(ReferenceMixin, db.Model):
    __tablename__ = 'deal_types'


class Direction(ReferenceMixin, db.Model):
    __tablename__ = 'deal_directions'


class Currency(ReferenceMixin, db.Model):
    __tablename__ = 'currencies'


class Deal(db.Model):
    __tablename__ = 'deals'
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(40), unique=True, nullable=False, default=lambda: number('SD'))
    creator_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    verifier_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'))
    counterparty_id = db.Column(db.Integer, db.ForeignKey('counterparties.id', ondelete='RESTRICT'), nullable=False)
    type_id = db.Column(db.Integer, db.ForeignKey('deal_types.id', ondelete='RESTRICT'), nullable=False)
    direction_id = db.Column(db.Integer, db.ForeignKey('deal_directions.id', ondelete='RESTRICT'), nullable=False)
    currency_id = db.Column(db.Integer, db.ForeignKey('currencies.id', ondelete='RESTRICT'), nullable=False)
    amount = db.Column(db.Numeric(20, 2), nullable=False)
    rate = db.Column(db.Numeric(9, 6), nullable=False)
    start = db.Column(db.Date, nullable=False)
    registered = db.Column(db.Date)
    end = db.Column(db.Date)
    status = db.Column(db.String(30), nullable=False, default='Черновик', index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now, onupdate=now)
    creator = db.relationship(User, foreign_keys=[creator_id])
    verifier = db.relationship(User, foreign_keys=[verifier_id])
    counterparty = db.relationship(Counterparty)
    deal_type = db.relationship(DealType)
    direction = db.relationship(Direction)
    currency = db.relationship(Currency)
    ticket = db.relationship('Ticket', back_populates='deal', uselist=False)
    payments = db.relationship('Payment', back_populates='deal', order_by='Payment.id')
    __mapper_args__ = {'version_id_col': version}
    __table_args__ = (
        CheckConstraint('amount > 0', name='positive_deal_amount'),
        CheckConstraint('rate >= 0', name='nonnegative_deal_rate'),
        CheckConstraint('registered IS NULL OR registered >= start', name='deal_registration_order'),
        CheckConstraint('"end" IS NULL OR "end" >= start', name='deal_end_order'),
        CheckConstraint('"end" IS NULL OR registered IS NULL OR "end" >= registered', name='deal_end_registration_order'),
        CheckConstraint('verifier_id IS NULL OR verifier_id != creator_id', name='separate_verifier'),
        CheckConstraint("status IN ('Черновик','На проверке','Внимание','Активна','Закрыта')", name='valid_deal_status'),
    )


class Ticket(db.Model):
    __tablename__ = 'tickets'
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(40), unique=True, nullable=False, default=lambda: number('TK'))
    deal_id = db.Column(db.Integer, db.ForeignKey('deals.id', ondelete='RESTRICT'), nullable=False, unique=True)
    status = db.Column(db.String(30), nullable=False, default='На согласовании')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=now)
    confirmed_at = db.Column(db.DateTime(timezone=True))
    signer_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'))
    rejection_reason = db.Column(db.String(500), nullable=False, default='')
    # Snapshot of the exact deal and payments submitted for review.
    snapshot = db.Column(db.JSON, nullable=False, default=dict)
    deal = db.relationship(Deal, back_populates='ticket')
    signer = db.relationship(User)
    __table_args__ = (CheckConstraint("status IN ('На согласовании','Подтвержден','Отклонен','Требует проверки')", name='valid_ticket_status'),)


class Payment(db.Model):
    __tablename__ = 'payments'
    id = db.Column(db.Integer, primary_key=True)
    number = db.Column(db.String(40), unique=True, nullable=False, default=lambda: number('PMT'))
    deal_id = db.Column(db.Integer, db.ForeignKey('deals.id', ondelete='RESTRICT'), nullable=False, index=True)
    currency_id = db.Column(db.Integer, db.ForeignKey('currencies.id', ondelete='RESTRICT'), nullable=False)
    date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(20, 2), nullable=False)
    account = db.Column(db.String(20), nullable=False)
    direction = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(30), nullable=False, default='Черновик')
    external_id = db.Column(db.String(100), unique=True)
    deal = db.relationship(Deal, back_populates='payments')
    currency = db.relationship(Currency)
    __table_args__ = (
        CheckConstraint('amount > 0', name='positive_payment_amount'),
        CheckConstraint('length(account) = 20', name='nostro_account_length'),
        CheckConstraint("direction IN ('Входящий','Исходящий')", name='valid_payment_direction'),
    )


class Operation(db.Model):
    __tablename__ = 'operations'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    deal_id = db.Column(db.Integer, db.ForeignKey('deals.id', ondelete='RESTRICT'), index=True)
    at = db.Column(db.DateTime(timezone=True), nullable=False, default=now, index=True)
    type = db.Column(db.String(80), nullable=False)
    object = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, nullable=False)
    before = db.Column(db.JSON)
    after = db.Column(db.JSON)
    user = db.relationship(User)
