#!/bin/sh
# Развёртывание временного HTTP-стенда на Linux.
set -eu
cd "$(dirname "$0")/.."
umask 077

die() { echo "$*" >&2; exit 1; }
as_root() {
    if [ "$(id -u)" = 0 ]; then "$@"
    elif command -v sudo >/dev/null; then sudo "$@"
    else die "Требуются права root или sudo."
    fi
}

[ "$#" -le 2 ] || die "Использование: sh scripts/demo.sh [IPv4 [порт]]"
port=${2:-80}
case "$port" in 0*|*[!0-9]*) die "Порт должен быть числом от 1 до 65535." ;; esac
[ "$port" -le 65535 ] || die "Порт должен быть числом от 1 до 65535."

if ! command -v curl >/dev/null || ! docker compose version >/dev/null 2>&1 ||
   ! docker buildx version >/dev/null 2>&1; then
    echo "Установка недостающих пакетов…"
    as_root sh scripts/install-docker.sh
fi

if docker info >/dev/null 2>&1; then
    engine() { docker "$@"; }
else
    engine() { as_root docker "$@"; }
    if ! engine info >/dev/null 2>&1; then as_root systemctl start docker; fi
fi
engine info >/dev/null || die "Docker Engine недоступен."
engine compose version >/dev/null || die "Требуется Docker Compose v2 или новее."
engine buildx version >/dev/null || die "Требуется Docker Buildx."

ipv4() {
    printf '%s\n' "$1" | awk -F. '
        NF != 4 || NR != 1 { exit 1 }
        { for(i=1; i<=4; i++) if ($i !~ /^[0-9]+$/ || $i > 255 || $i ~ /^0[0-9]/) exit 1 }
        END { if (!NR) exit 1 }'
}

mkdir -p .local
chmod 700 .local
accounts=.local/demo-accounts
config=.env.demo
# Повторный запуск сохраняет выбранный адрес. Значения из файла не исполняются.
if [ "$#" = 0 ] && [ -f "$config" ]; then
    host=$(sed -n 's/^INTAKE_HOST=//p' "$config")
    port=$(sed -n 's/^INTAKE_PORT=//p' "$config")
    case "$port" in ''|0*|*[!0-9]*) die "Некорректный порт в $config." ;; esac
    [ "$port" -le 65535 ] || die "Некорректный порт в $config."
elif [ "$#" -ge 1 ]; then
    host=$1
else
    host=$(printf '%s\n' "${SSH_CONNECTION:-}" | awk '{print $3}')
    case "$host" in
        ''|*:*|10.*|127.*|192.168.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*|169.254.*|100.*)
            host=$(curl -4fsS --max-time 8 https://api.ipify.org || true)
            ;;
    esac
fi
ipv4 "$host" || die "Укажите IPv4 вручную: sh scripts/demo.sh IP [порт]"
origin="http://$host"
if [ "$port" != 80 ]; then origin="$origin:$port"; fi

echo "Демонстрационный стенд $origin — HTTP без шифрования. Только вымышленные данные."
tmp=$(mktemp -d .local/deploy.XXXXXX)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
{
    echo "INTAKE_HOST=$host"
    echo "INTAKE_PORT=$port"
    echo "INTAKE_PUBLISH=0.0.0.0:$port"
    echo "INTAKE_ORIGIN=$origin"
} > "$tmp/config"
unset INTAKE_ORIGIN INTAKE_PUBLISH
compose() { engine compose --env-file "$tmp/config" -f compose.yaml "$@"; }
compose config --quiet
if [ ! -f "$accounts" ]; then
    for name in admin reviewer client; do
        password=$(od -An -N 18 -tx1 /dev/urandom | tr -d ' \n')
        [ "${#password}" = 36 ] || die "Не удалось создать пароль."
        printf '%s@example.com %s\n' "$name" "$password"
    done > "$tmp/accounts"
    ln "$tmp/accounts" "$accounts"
fi
chmod 600 "$accounts"

echo "Сборка приложения…"
compose build api
compose build frontend
echo "Запуск БД, миграций, API и фоновой очистки…"
compose up -d --no-build api worker || { compose ps -a >&2; exit 1; }
compose exec -T api python -m app.demo < "$accounts"
compose up -d --no-deps --no-build --force-recreate frontend ||
    die "Nginx не запустился. Проверьте порт $port или укажите другой: sh scripts/demo.sh $host 8080"
echo "Проверка интерфейса и API через Nginx…"
check() { curl --noproxy '*' -fsS --max-time 4 -o /dev/null "http://127.0.0.1:$port$1"; }
for attempt in $(seq 1 60); do
    if check / 2>/dev/null && check /api/v1/ready 2>/dev/null &&
       check /api/docs 2>/dev/null && check /api/openapi.json 2>/dev/null; then
        compose ps --status running --services | grep -qx worker ||
            die "Фоновый процесс не запущен. Проверьте docker compose logs worker."
        mv "$tmp/config" "$config"
        printf '\nСтенд готов.\nПриложение  %s/\nSwagger     %s/api/docs\n' "$origin" "$origin"
        printf 'Учётные записи в %s\n' "$accounts"
        cat "$accounts"
        exit 0
    fi
    sleep 2
done
compose ps -a >&2
die "Стенд не ответил на порту $port. Проверьте docker compose logs --tail=80 api frontend."
