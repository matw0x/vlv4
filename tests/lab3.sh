#!/usr/bin/env bash
# Тестирование ЛР № 3. Запуск из корня проекта: bash tests/lab3.sh
set -eo pipefail
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab3_log.txt) 2>&1
R=/api/v1/lab3/report
PERIOD=(-d from_term=2025-1 -d to_term=2026-1)

title "Тест 0. Контейнеры и объём данных"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Status}}' lab3 gateway postgres neo4j redis mongo
docker compose exec -T postgres psql -U admin -d university -c "SELECT (SELECT count(*) FROM study_groups) AS groups, (SELECT count(*) FROM students) AS students, (SELECT count(*) FROM attendance) AS attendance;"

title "Тест 1. Без токена (ожидается 401) и без права lab3 (ожидается 403)"
expect_http 401 $R --data-urlencode "group=ИБ-23" "${PERIOD[@]}"
expect_http 403 $R -H "Authorization: Bearer $(token viewer 'Viewer-2026!')" --data-urlencode "group=ИБ-23" "${PERIOD[@]}"

title "Тест 2. Несуществующая группа (ожидается 404) и неверный период (ожидается 422)"
expect_http 404 $R -H "$AUTH" --data-urlencode "group=XX-99" "${PERIOD[@]}"
expect_http 422 $R -H "$AUTH" --data-urlencode "group=ИБ-23" -d from_term=2026-1 -d to_term=2025-1

title "Тест 3. ОСНОВНОЙ СЦЕНАРИЙ: группа ИБ-23, семестры 2025-1 … 2026-1"
curl -fskS -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИБ-23" "${PERIOD[@]}" > tests/logs/lab3_main.json
$SHOW lab3 < tests/logs/lab3_main.json

title "Тест 4. Один курс ПИ-ВЕБ в расписании двух групп с разными кафедрами"
docker compose exec -T neo4j cypher-shell -u neo4j -p password123 "
MATCH (gd:Department)<-[:BELONGS_TO]-(g:Group)-[s:SCHEDULED]->(:Lesson {kind: 'лекция'})
      -[:PART_OF]->(c:Course {code: 'ПИ-ВЕБ'})-[:BELONGS_TO]->(d:Department)
WHERE g.code IN ['ИБ-23', 'ПИ-23'] AND s.term = '2025-2'
RETURN DISTINCT g.code AS group_code, c.code AS course, gd.code AS group_department, d.code AS course_department,
       gd = d AS counted ORDER BY group_code;"
curl -fskS -G "$GW$R" -H "$AUTH" --data-urlencode "group=ПИ-23" "${PERIOD[@]}" > tests/logs/lab3_pi.json
python3 - <<'PY'
import json
from pathlib import Path

for case, group, expected in [("main", "ИБ-23", False), ("pi", "ПИ-23", True)]:
    report = json.loads(Path(f"tests/logs/lab3_{case}.json").read_text())
    codes = {c["course_code"] for c in report["courses"]}
    assert report["group"]["_id"] == group and ("ПИ-ВЕБ" in codes) == expected
    print(group, "→", ", ".join(sorted(codes)))
PY

title "Тест 5. Период из одного семестра 2026-1: только курсы этого семестра"
curl -fskS -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИБ-23" -d from_term=2026-1 -d to_term=2026-1 | tee tests/logs/lab3_autumn.json | $SHOW lab3 | sed -n '/>>> Отчёт/,$p' | sed -n '1,8p'

title "Тест 6. Группа ИВТ-23 (кратко)"
curl -fskS -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИВТ-23" "${PERIOD[@]}" | tee tests/logs/lab3_ivt.json | $SHOW lab3 | sed -n '/>>> Отчёт/,$p' | sed -n '1,8p'

title "Тест 7. Сверка всего отчёта с PostgreSQL и планы запросов"
curl -fskS -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИБ-23" -d from_term=2024-1 -d to_term=2024-2 > tests/logs/lab3_empty.json
for case in main pi autumn ivt empty; do
  docker compose exec -T lab3 python -c "$(cat tests/check_report.py)" < "tests/logs/lab3_${case}.json"
done

echo; echo "Журнал сохранён в tests/logs/lab3_log.txt"
