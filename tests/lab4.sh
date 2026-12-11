#!/usr/bin/env bash
# Тестирование ЛР № 4 (CDC). Запуск из корня проекта: bash tests/lab4.sh
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab4_log.txt) 2>&1

title "Тест 0. Контейнеры стенда CDC"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}' \
  pg-cdc zookeeper broker schema-registry kafka-connect kafka-ui lab4-setup lab4 elasticsearch redis

title "Тест 1. Журнал подготовки: схема и данные предыдущего семестра, wal2json, публикация, коннекторы"
docker logs lab4-setup 2>&1 | tail -n 12

title "Тест 2. PostgreSQL: настройки postgresql.conf, модуль wal2json, публикация pub, слот Debezium"
docker exec pg-cdc psql -U admin -d university -c "SELECT name, setting FROM pg_settings WHERE name IN ('wal_level', 'max_wal_senders', 'max_replication_slots');"
docker exec pg-cdc sh -c 'ls /usr/lib/postgresql/17/lib/ | grep wal2json'
docker exec pg-cdc psql -U admin -d university -c "SELECT pubname, puballtables, pubviaroot FROM pg_publication;"
docker exec pg-cdc psql -U admin -d university -c "SELECT slot_name, plugin, slot_type, active FROM pg_replication_slots;"

title "Тест 3. Kafka: топики CDC и число сообщений (начальный снимок)"
docker exec broker kafka-run-class kafka.tools.GetOffsetShell --bootstrap-server broker:29092 --topic 'cdc\..*' 2>/dev/null | sort
echo; echo "Первое сообщение топика cdc.public.students (Avro, схема из Schema Registry):"
docker exec schema-registry kafka-avro-console-consumer --bootstrap-server broker:29092 --topic cdc.public.students \
  --from-beginning --max-messages 1 --property schema.registry.url=http://localhost:8081 2>/dev/null | grep '^{' | cut -c1-600
echo; echo "Схемы в Schema Registry:"; curl -s localhost:8081/subjects; echo

title "Тест 4. Elasticsearch: индексы, созданные Elasticsearch Sink (все топики)"
curl -s "localhost:9200/_cat/indices/cdc.*?v&s=index&h=index,docs.count"

title "Тест 5. Redis: ключи, созданные Redis Sink (только кешируемая таблица students)"
echo "Ключей cdc-student-*: $(docker exec redis redis-cli --scan --pattern 'cdc-student-*' | wc -l)"
docker exec redis redis-cli GET cdc-student-2301001 | cut -c1-300

title "Тест 6. Доступ через API Gateway: без права lab4 (ожидается 403) и состояние коннекторов"
curl -sk -w '\nHTTP-код: %{http_code}\n' "$GW/api/v1/lab4/status" -H "Authorization: Bearer $(token viewer 'Viewer-2026!')"
curl -sk "$GW/api/v1/lab4/status" -H "$AUTH" | $SHOW lab4-status

title "Тест 7. ОСНОВНОЙ СЦЕНАРИЙ: Create, Update, Delete в PostgreSQL и доставка в Elasticsearch и Redis"
curl -sk -X POST "$GW/api/v1/lab4/check" -H "$AUTH" > tests/logs/lab4_main.json
$SHOW lab4 < tests/logs/lab4_main.json

title "Тест 8. События тестового студента в топике Kafka (c — create, u — update, d — delete)"
docker exec schema-registry kafka-avro-console-consumer --bootstrap-server broker:29092 --topic cdc.public.students \
  --from-beginning --timeout-ms 8000 --property schema.registry.url=http://localhost:8081 2>/dev/null \
  | grep '^{' | grep 9999001 | python3 -c '
import sys, json
for line in sys.stdin:
    e = json.loads(line)
    after = (e.get("after") or {}).get("cdc.public.students.Value") or {}
    print("op =", e["op"], "| email после изменения:", after.get("email", {}).get("string") if after else None)'

title "Тест 9. Kafka UI (замена Control Center)"
curl -s -o /dev/null -w "http://localhost:8080 -> HTTP %{http_code}\n" localhost:8080

echo; echo "Журнал сохранён в tests/logs/lab4_log.txt"
