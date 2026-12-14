#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Использование: ./deploy.sh [start|demo [reset|T-001]|case T-001|db-start|db-stop]

  start     Подготовить окружение и запустить MM Deals на http://127.0.0.1:5000.
  demo      Запустить или продолжить последовательный прогон T-001–T-010.
  demo reset  Очистить данные последовательного прогона и начать с T-001.
  demo T-001  Запустить отдельный кейс, например T-101.
  case      Подготовить следующий отдельный кейс в работающем отдельном стенде.
  db-start  Запустить только PostgreSQL и дождаться его готовности.
  db-stop   Остановить только PostgreSQL, сохранив данные и процесс Flask.

Без аргументов выполняется start. Настройки берутся из .env.
EOF
}

fail() {
    printf 'Ошибка: %s\n' "$*" >&2
    exit 1
}

mode=${1:-start}
case_id=${2:-sequence}

case "$mode" in
    -h|--help)  usage; exit 0 ;;
    demo)      [[ $# -le 2 ]] || { usage >&2; exit 2; } ;;
    case)      [[ $# -eq 2 ]] || { usage >&2; exit 2; } ;;
    start|db-start|db-stop) [[ $# -le 1 ]] || { usage >&2; exit 2; } ;;
    *) usage >&2; exit 2 ;;
esac

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# Use the same settings for Compose and Flask, even after a PMI session.
unset DATABASE_URL POSTGRES_PORT POSTGRES_PASSWORD SECRET_KEY COOKIE_SECURE MM_DEMO_PASSWORD

command -v docker >/dev/null || fail "Установите Docker с плагином Compose."
docker compose version >/dev/null || fail "Команда docker compose недоступна."

compose() {
    local env_file=.env
    [[ -f $env_file ]] || env_file=.env.example
    docker compose --project-name mm_deals --file compose.yaml --env-file "$env_file" "$@"
}

case "$mode" in
    db-start) compose up -d --wait postgres; exit ;;
    db-stop)  compose stop postgres; exit ;;
esac

command -v flock >/dev/null || fail "Установите flock (пакет util-linux)."
if [[ $mode == case ]]; then
    [[ -x .venv/bin/python && -f .venv/.pmi.lock ]] || fail "Для отдельного кейса сначала запустите ./deploy.sh demo $case_id."
    exec 8<.venv/.pmi.lock
    if flock -n 8; then fail "Для отдельного кейса сначала запустите ./deploy.sh demo $case_id."; fi
    exec .venv/bin/python -m mm_deals.pmi prepare "$case_id"
fi

command -v python3 >/dev/null || fail "Установите Python 3.11 или новее."
mkdir -p .venv
exec 9>.venv/.deploy.lock
flock -n 9 || fail "Скрипт запуска MM Deals уже работает."

python3 - <<'PY'
import socket
import sys

if sys.version_info < (3, 11):
    sys.exit("Нужен Python 3.11 или новее.")
with socket.socket() as sock:
    if sock.connect_ex(("127.0.0.1", 5000)) == 0:
        sys.exit("Порт 5000 уже занят. Остановите текущий Flask перед новым запуском. "
                 "Чтобы поднять только БД, выполните ./deploy.sh db-start.")
PY

if [[ ! -x .venv/bin/python ]]; then
    python3 -m venv .venv
fi
python=.venv/bin/python
"$python" -m pip install --disable-pip-version-check -r requirements.lock.txt

if [[ ! -e .env ]]; then
    (umask 077; set -o noclobber; cat .env.example > .env)
fi

"$python" - <<'PY'
from secrets import token_hex
from dotenv import dotenv_values, set_key
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

settings = dotenv_values(".env")
defaults = dotenv_values(".env.example")
try:
    url = make_url(settings.get("DATABASE_URL", defaults["DATABASE_URL"]))
    port = int(settings.get("POSTGRES_PORT") or defaults["POSTGRES_PORT"])
except (ArgumentError, ValueError):
    raise SystemExit("Проверьте DATABASE_URL и POSTGRES_PORT в .env.") from None

if url.host not in ("127.0.0.1", "localhost") or url.port != port:
    raise SystemExit("DATABASE_URL в .env должен указывать на локальный PostgreSQL и порт POSTGRES_PORT.")
if not settings.get("SECRET_KEY"):
    set_key(".env", "SECRET_KEY", token_hex(32), quote_mode="never")
PY

compose up -d --wait postgres
if [[ $mode == demo ]]; then
    if [[ $case_id != sequence && $case_id != reset ]]; then
        exec 8>.venv/.pmi.lock
        flock -n 8 || fail "Стенд отдельных кейсов ПМИ уже запущен."
    fi
    exec "$python" -m mm_deals.pmi serve "$case_id"
fi

"$python" -m flask --app app db upgrade

users_exist=$("$python" - <<'PY'
from sqlalchemy import select
from app import app
from mm_deals.models import User, db

with app.app_context():
    print("yes" if db.session.scalar(select(User.id).limit(1)) is not None else "no")
PY
)

if [[ $users_exist == yes ]]; then
    printf '%s\n' 'Используются существующие учётные записи.'
else
    [[ -t 0 ]] || fail "База без учётных записей. Запустите start в терминале, чтобы создать администратора."
    printf '%s\n' 'Создайте первую учётную запись администратора.'
    "$python" -m flask --app app create-user --role admin
fi

printf '%s\n' 'MM Deals: http://127.0.0.1:5000 (Ctrl+C останавливает Flask).'
exec "$python" app.py
