#!/usr/bin/env bash
# ЛР № 4 и № 5 целиком: PostgreSQL (CDC) -> Debezium -> Kafka -> Elasticsearch, Redis, Neo4j, MongoDB + веб-интерфейсы.
# Использование: bash lab45.sh [up | reset | status | down | logs | exec]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export COMPOSE_PROJECT_NAME=storage-lab45
export COMPOSE_FILE=docker-compose.yml:docker-compose.labs.yml:docker-compose.lab4.yml:docker-compose.ui.yml
if [[ ! -f .env && -z ${JWT_SECRET:-} ]]; then
    JWT_SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
    export JWT_SECRET
fi

# lab4-setup: схема и данные в pg-cdc, публикация pub, регистрация всех 6 коннекторов (ЛР № 4 и № 5)
SERVICES="lab4-setup kafka-ui adminer mongo-express redis-commander elasticvue"

stop_old_standalone() {   # отдельный стенд lab4.sh занимает те же порты (8080, 8081, 8443)
    local old
    old=$(docker ps -q --filter "label=com.docker.compose.project=storage-lab4" || true)
    if [[ -n $old ]]; then
        echo 'Останавливаю старый стенд lab4.sh (порты заняты)…'
        docker stop $old >/dev/null
    fi
}

remove_foreign_containers() {   # у части служб в Compose заданы фиксированные имена; старые контейнеры с ними мешают запуску
    local name project
    for name in redis mongo neo4j elasticsearch zookeeper broker schema-registry kafka-connect kafka-ui pg-cdc lab4-setup; do
        project=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$name" 2>/dev/null) || continue
        if [[ $project != "$COMPOSE_PROJECT_NAME" ]]; then
            echo "Удаляю старый контейнер $name (проект «${project:--}»). Данные в каталоге data/ не затрагиваются."
            docker rm -f "$name" >/dev/null
        fi
    done
}

urls() {
cat <<'EOF'

Готово. Открывайте в браузере:
  Kafka UI (топики, Kafka Connect)  http://localhost:8080
  Kafka Connect REST (конфиги)      http://localhost:8083/connectors?expand=status
  PostgreSQL — Adminer              http://localhost:8082/?pgsql=pg-cdc&username=admin&db=university   пароль admin123
  Elasticsearch — Elasticvue        http://localhost:8086   (кластер http://localhost:9200)
  Redis — Redis Commander           http://localhost:8085
  Neo4j Browser                     http://localhost:7474   neo4j / password123   (bolt://localhost:7687)
  MongoDB — Mongo Express           http://localhost:8084   база university_cdc
EOF
}

case "${1:-up}" in
    up)
        stop_old_standalone
        remove_foreign_containers
        docker compose up -d --build $SERVICES
        echo 'Жду завершения lab4-setup (генерация данных и регистрация коннекторов)…'
        docker compose logs -f lab4-setup || true
        code=$(docker inspect -f '{{.State.ExitCode}}' "$(docker compose ps -aq lab4-setup)")
        if [[ $code != 0 ]]; then
            echo "lab4-setup завершился с ошибкой ($code). Смотрите: bash lab45.sh logs --tail=50 lab4-setup" >&2
            exit 1
        fi
        urls
        ;;
    reset)
        # Полная очистка: PostgreSQL CDC, Kafka (тома) и данные Redis/Mongo/Neo4j/Elasticsearch (каталоги data/).
        # Данные ЛР № 1–3 в этих хранилищах тоже удаляются; их заново создаёт загрузчик: bash lab45.sh exec loader true
        docker compose down -v --remove-orphans
        mkdir -p data
        docker run --rm --entrypoint sh -v "$PWD/data:/data" redis:7.4 -c \
            'for d in redis mongo neo4j elasticsearch; do [ -d /data/$d ] && find /data/$d -mindepth 1 -delete; done; true'
        exec bash "$0" up
        ;;
    status)
        docker compose ps -a --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
        echo
        curl -s --max-time 5 'http://localhost:8083/connectors?expand=status' | python3 -c '
import json, sys
for name, c in json.load(sys.stdin).items():
    print(f"{name:24} {c[\"status\"][\"connector\"][\"state\"]:8} tasks: {[t[\"state\"] for t in c[\"status\"][\"tasks\"]]}")
' || echo 'Kafka Connect пока не отвечает'
        ;;
    down) docker compose down ;;
    logs|exec) exec docker compose "$@" ;;
    *) echo 'Использование: bash lab45.sh [up | reset | status | down | logs | exec]' >&2; exit 2 ;;
esac