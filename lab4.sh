#!/usr/bin/env bash
# Отдельная ЛР № 4. Все команды используют один и тот же проект Docker Compose.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export COMPOSE_PROJECT_NAME=storage-lab4
export COMPOSE_FILE=docker-compose.yml:docker-compose.labs.yml:docker-compose.lab4.yml:lab4/standalone.yml
if [[ ! -f .env && -z ${JWT_SECRET:-} ]]; then
    JWT_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
    export JWT_SECRET
fi

wait_for_lab4_http() {
    # При старте порт уже может быть открыт, пока Uvicorn ещё не принимает TLS.
    for attempt in {1..45}; do
        if curl --noproxy '*' -kfs --max-time 3 "$1" -o /dev/null; then return 0; fi
        sleep 2
    done
    echo "Нет ответа от $1. Проверьте bash lab4.sh ps и bash lab4.sh logs --tail=30 $2" >&2
    return 1
}

case "${1:-up}" in
    up)
        docker compose build pg-cdc kafka-connect lab4
        docker compose up -d --no-build gateway kafka-ui
        echo 'Ожидаю шлюз, Kafka UI и начальную загрузку данных…'
        wait_for_lab4_http https://localhost:8443/docs gateway
        wait_for_lab4_http http://localhost:8080/api/clusters/lab4/topics kafka-ui
        docker compose exec -T lab4 python - < tests/check_snapshot.py
        echo 'ЛР № 4 готова. Swagger — https://localhost:8443/docs   Kafka UI — http://localhost:8080'
        echo 'Один студент — bash lab4.sh demo. Все проверки — bash lab4.sh test.'
        ;;
    demo)
        source tests/common.sh
        curl -fskS "$GW/api/v1/lab4/status" -H "$AUTH" | python3 tests/show.py lab4-status
        curl -fskS -X POST "$GW/api/v1/lab4/check" -H "$AUTH" | python3 tests/show.py lab4
        ;;
    test) exec bash tests/lab4.sh ;;
    ps) docker compose ps -a --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}' ;;
    logs|exec|stop) exec docker compose "$@" ;;
    *) echo 'Использование: bash lab4.sh [up | demo | test | ps | logs | exec | stop]' >&2; exit 2 ;;
esac
