#!/usr/bin/env bash
# ЛР № 5. Запуск из корня проекта через bash tests/lab5.sh
set -eo pipefail
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab5_log.txt) 2>&1
R=/api/v1/lab5

title "Тест 0. Сервисы ЛР № 5 и режим репликации students"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Status}}' pg-cdc broker kafka-connect neo4j mongo lab5 gateway
docker compose exec -T pg-cdc psql -U admin -d university -c "SELECT relname, relreplident = 'f' AS full_identity FROM pg_class WHERE oid = 'students'::regclass;"

title "Тест 1. Проверка JWT и права lab5"
expect_http 401 "$R/status"
expect_http 403 "$R/status" -H "Authorization: Bearer $(token viewer 'Viewer-2026!')"

title "Тест 2. Состояние коннекторов и задач через шлюз"
curl -fskS "$GW$R/status" -H "$AUTH" | $SHOW lab5-status

title "Тест 3. Сверка групп, студентов и расписания с PostgreSQL"
docker compose exec -T lab5 python - < tests/check_graph.py

title "Тест 4. Создание, перевод в другую группу со сменой почты и удаление студента"
curl -fskS -X POST "$GW$R/check" -H "$AUTH" > tests/logs/lab5_main.json
$SHOW lab5 < tests/logs/lab5_main.json

title "Тест 5. После удаления сохранились обе группы и остальные студенты"
docker compose exec -T lab5 python - < tests/check_graph.py
title "Тест 6. Переименование группы сохраняет вложенную карточку, затем удаляем обе записи"
docker compose exec -T lab5 python - < tests/check_group.py
echo; echo "Журнал сохранён в tests/logs/lab5_log.txt"
