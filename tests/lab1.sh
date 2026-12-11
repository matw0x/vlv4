#!/usr/bin/env bash
# Тестирование ЛР № 1 (и аутентификации шлюза). Запуск из корня проекта: bash tests/lab1.sh
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab1_log.txt) 2>&1
R=/api/v1/lab1/report
MAIN=(--data-urlencode "phrase=микросервисная архитектура" -d from_term=2025-1 -d to_term=2026-1)

title "Тест 0. Контейнеры и журнал загрузчика"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}' loader lab1 gateway postgres elasticsearch neo4j redis mongo
docker logs loader 2>&1 | tail -n 7

title "Тест 1. Вызов без токена (ожидается 401)"
call $R "${MAIN[@]}"

title "Тест 2. Неверный пароль (ожидается 401)"
curl -sk -w '\nHTTP-код: %{http_code}\n' -X POST $GW/auth/token -H 'Content-Type: application/json' -d '{"username":"student","password":"wrong"}'

title "Тест 3. Пользователь viewer без права lab1 (ожидается 403)"
call $R -H "Authorization: Bearer $(token viewer 'Viewer-2026!')" "${MAIN[@]}"

title "Тест 4. Содержимое JWT пользователя student"
echo "$TOKEN" | $SHOW token

title "Тест 5. Подделанная подпись токена (ожидается 401)"
call $R -H "Authorization: Bearer ${TOKEN%?????}AAAAA" "${MAIN[@]}"

title "Тест 6. Токен с верной подписью, но истёкшим сроком (ожидается 401)"
EXPIRED=$(python3 - <<'PY'
import base64, hashlib, hmac, json, time
secret = open(".env").read().split("JWT_SECRET=")[1].split()[0]
b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
now = int(time.time())
head, body = b64({"alg": "HS256", "typ": "JWT"}), b64({"sub": "student", "scope": "lab1", "iat": now - 3600, "exp": now - 1800})
sign = base64.urlsafe_b64encode(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
print(f"{head}.{body}.{sign}")
PY
)
call $R -H "Authorization: Bearer $EXPIRED" "${MAIN[@]}"

title "Тест 7. Начало периода позже конца (ожидается 422)"
call $R -H "$AUTH" --data-urlencode "phrase=микросервисная архитектура" -d from_term=2026-1 -d to_term=2025-1

title "Тест 8. ОСНОВНОЙ СЦЕНАРИЙ: «микросервисная архитектура», семестры 2025-1 … 2026-1"
curl -sk -G "$GW$R" -H "$AUTH" "${MAIN[@]}" > tests/logs/lab1_main.json
$SHOW lab1 < tests/logs/lab1_main.json

title "Тест 9. Другая словоформа «микросервисной архитектуры», один семестр 2026-1"
curl -sk -G "$GW$R" -H "$AUTH" --data-urlencode "phrase=микросервисной архитектуры" -d from_term=2026-1 -d to_term=2026-1 | $SHOW lab1-short

title "Тест 10. Одиночный термин «нормализация», семестр 2025-1"
curl -sk -G "$GW$R" -H "$AUTH" --data-urlencode "phrase=нормализация" -d from_term=2025-1 -d to_term=2025-1 | $SHOW lab1-short

title "Тест 11. Термина нет в лекциях «квантовые вычисления» (ожидается пустой отчёт)"
curl -sk -G "$GW$R" -H "$AUTH" --data-urlencode "phrase=квантовые вычисления" -d from_term=2025-1 -d to_term=2026-1 | $SHOW lab1-short

title "Тест 12. Отсечение секций attendance: запрос шага 3 с параметрами основного сценария"
SQL=$(python3 -c '
import json; t = json.load(open("tests/logs/lab1_main.json"))["trace"][2]; p = t["request"]["params"]
arr = lambda xs: "ARRAY[" + ",".join(repr(str(x)) if isinstance(x, str) else str(x) for x in xs) + "]"
sql = t["request"]["sql"].replace("%(terms)s", arr(p["terms"])).replace("%(sessions)s", arr(p["sessions"]))
print("EXPLAIN (COSTS OFF) " + sql.replace("%(students)s", arr(p["students"])).replace("%(limit)s", str(p["limit"])))')
docker exec postgres psql -U admin -d university -c "$SQL" | grep -E "Scan|Limit|Sort|Aggregate|QUERY"

title "Тест 13. Независимая сверка студента № 1 основного отчёта прямыми запросами"
RB=$(python3 -c 'import json; print(json.load(open("tests/logs/lab1_main.json"))["students"][0]["student"]["record_book"])')
IDS=$(python3 -c 'import json; print(",".join(str(x["lesson_id"]) for x in json.load(open("tests/logs/lab1_main.json"))["trace"][0]["result"]))')
echo "Neo4j — лекции с термином в расписании группы студента $RB за период:"
SESSIONS=$(docker exec neo4j cypher-shell -u neo4j -p password123 --format plain "
MATCH (st:Student {record_book: '$RB'})-[:MEMBER_OF]->(:Group)-[s:SCHEDULED]->(l:Lesson)
WHERE l.id IN [$IDS] AND s.term IN ['2025-1', '2025-2', '2026-1'] RETURN s.schedule_id" | tail -n +2 | paste -sd,)
echo "  занятия (schedule_id): $SESSIONS"
echo "PostgreSQL — отметки студента по этим занятиям:"
docker exec postgres psql -U admin -d university -c "SELECT count(*) AS total, count(*) FILTER (WHERE attended) AS attended,
  round(100.0 * count(*) FILTER (WHERE attended) / count(*), 2) AS pct FROM attendance WHERE record_book = '$RB' AND schedule_id IN ($SESSIONS);"
echo "Redis — карточка:"
docker exec redis redis-cli HGETALL "student:$RB" | paste - - | head -6

title "Тест 14. Журнал API Gateway"
docker logs gateway 2>&1 | grep -E '"(GET|POST) /(api|auth)' | tail -n 12 | sed -E 's/phrase=[^&]*&//' | cut -c1-120

echo; echo "Журнал сохранён в tests/logs/lab1_log.txt"
