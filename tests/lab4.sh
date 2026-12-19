#!/usr/bin/env bash
# Тестирование ЛР № 4 (CDC). Запуск из корня проекта: bash tests/lab4.sh
set -eo pipefail
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab4_log.txt) 2>&1

title "Тест 0. Контейнеры стенда CDC"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}' \
  pg-cdc zookeeper broker schema-registry kafka-connect kafka-ui lab4-setup lab4 elasticsearch redis

title "Тест 1. Журнал подготовки: схема и данные предыдущего семестра, wal2json, публикация, коннекторы"
docker compose logs --no-log-prefix lab4-setup 2>&1 | tail -n 12

title "Тест 2. PostgreSQL: настройки postgresql.conf, модуль wal2json, публикация pub, слот Debezium"
docker compose exec -T pg-cdc psql -U admin -d university -c "SELECT name, setting FROM pg_settings WHERE name IN ('wal_level', 'max_wal_senders', 'max_replication_slots');"
docker compose exec -T pg-cdc sh -c 'ls /usr/lib/postgresql/17/lib/ | grep wal2json'
docker compose exec -T pg-cdc psql -U admin -d university -c "SELECT pubname, puballtables, pubviaroot FROM pg_publication;"
docker compose exec -T pg-cdc psql -U admin -d university -c "SELECT slot_name, plugin, slot_type, active FROM pg_replication_slots;"

title "Тест 3. Kafka: топики CDC и конечные смещения (снимок и последующие изменения)"
docker compose exec -T broker kafka-run-class kafka.tools.GetOffsetShell --bootstrap-server broker:29092 --topic 'cdc\..*' 2>/dev/null | sort
echo; echo "Первое сообщение топика cdc.public.students (Avro, схема из Schema Registry):"
docker compose exec -T schema-registry kafka-avro-console-consumer --bootstrap-server broker:29092 --topic cdc.public.students \
  --from-beginning --timeout-ms 30000 --max-messages 1 --property schema.registry.url=http://localhost:8081 2>/dev/null | grep '^{' | cut -c1-600
echo; echo "Схемы в Schema Registry:"; curl -fsS "${REGISTRY_URL:-http://localhost:8081}/subjects"; echo

title "Тест 4. Elasticsearch: индексы, созданные Elasticsearch Sink (все топики)"
docker compose exec -T lab4 python - < tests/check_snapshot.py

title "Тест 5. Redis: ключи, созданные Redis Sink (только кешируемая таблица students)"
echo "Ключей cdc-student-*: $(docker compose exec -T redis redis-cli --scan --pattern 'cdc-student-*' | wc -l)"
docker compose exec -T redis redis-cli GET cdc-student-2201001 | cut -c1-300

title "Тест 6. Доступ через API Gateway: без права lab4 (ожидается 403) и состояние коннекторов"
expect_http 401 /api/v1/lab4/status
expect_http 403 /api/v1/lab4/status -H "Authorization: Bearer $(token viewer 'Viewer-2026!')"
curl -fskS "$GW/api/v1/lab4/status" -H "$AUTH" | $SHOW lab4-status

title "Тест 7. ОСНОВНОЙ СЦЕНАРИЙ: Create, Update, Delete в PostgreSQL и доставка в Elasticsearch и Redis"
curl -fskS -X POST "$GW/api/v1/lab4/check" -H "$AUTH" > tests/logs/lab4_main.json
$SHOW lab4 < tests/logs/lab4_main.json

title "Тест 8. События тестового студента в топике Kafka (c — create, u — update, d — delete)"
docker compose exec -T schema-registry kafka-avro-console-consumer --bootstrap-server broker:29092 --topic cdc.public.students \
  --from-beginning --timeout-ms 8000 --property schema.registry.url=http://localhost:8081 2>/dev/null \
  | grep '^{' | python3 -c '
import sys, json
rb = json.load(open("tests/logs/lab4_main.json"))["student"]
ops = []
for line in sys.stdin:
    if rb not in line:
        continue
    e = json.loads(line)
    after = (e.get("after") or {}).get("cdc.public.students.Value") or {}
    ops.append(e["op"])
    print("op =", e["op"], "| email после изменения:", after.get("email", {}).get("string") if after else None)
assert ops == ["c", "u", "d"], ops'

title "Тест 9. Kafka UI (замена Control Center)"
curl -fsS localhost:8080/api/clusters/lab4/topics | python3 -c '
import sys, json
topics = [t for t in json.load(sys.stdin)["topics"] if t["name"].startswith("cdc.public.")]
for t in topics:
    print(t["name"], "offsetMax =", t["partitions"][0]["offsetMax"])
assert len(topics) == 11 and all(t["partitions"][0]["offsetMax"] > 0 for t in topics)'

title "Тест 10. Создание, изменение и удаление связи с составным ключом в Elasticsearch"
docker compose exec -T lab4 python - < tests/check_composite.py

echo; echo "Журнал сохранён в tests/logs/lab4_log.txt"
