import os
import secrets
from datetime import timedelta

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template
from flask_migrate import Migrate
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import HTTPException

from .models import db


def create_app(config=None):
    load_dotenv()
    app = Flask(__name__, template_folder='../templates', static_folder='../static')
    app.config.update(
        SECRET_KEY=os.getenv('SECRET_KEY') or secrets.token_hex(32),
        SQLALCHEMY_DATABASE_URI=os.getenv('DATABASE_URL', 'postgresql+psycopg://mm_deals:mm_deals_local@127.0.0.1:5433/mm_deals'),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={'pool_pre_ping': True},
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.getenv('COOKIE_SECURE', 'false').lower() == 'true',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    if config:
        app.config.update(config)
    db.init_app(app)
    Migrate(app, db, compare_type=True)

    from .api import api, ApiError
    from .commands import register_commands
    app.register_blueprint(api, url_prefix='/api')
    register_commands(app)

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.errorhandler(ApiError)
    def api_error(error):
        db.session.rollback()
        return jsonify(error=error.message, fields=error.fields), error.status

    @app.errorhandler(IntegrityError)
    def integrity_error(error):
        db.session.rollback()
        return jsonify(error='Запись уже существует или нарушены ограничения данных.'), 409

    @app.errorhandler(StaleDataError)
    def stale_error(error):
        db.session.rollback()
        return jsonify(error='Данные изменены другим пользователем. Обновите страницу.'), 409

    @app.errorhandler(HTTPException)
    def http_error(error):
        if not error.code or not (400 <= error.code < 600):
            return error
        db.session.rollback()
        return jsonify(error=error.description), error.code

    @app.errorhandler(500)
    def server_error(error):
        db.session.rollback()
        return jsonify(error='Ошибка сервера. Попробуйте позднее.'), 500

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        from flask import request
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    return app
