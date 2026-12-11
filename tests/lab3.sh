#!/usr/bin/env bash
# Тестирование ЛР № 3. Запуск из корня проекта: bash tests/lab3.sh
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab3_log.txt) 2>&1
R=/api/v1/lab3/report
PERIOD=(-d from_term=2025-1 -d to_term=2026-1)

title "Тест 0. Контейнеры и объём данных"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Status}}' lab3 gateway postgres neo4j redis mongo
docker exec postgres psql -U admin -d university -c "SELECT (SELECT count(*) FROM study_groups) AS groups, (SELECT count(*) FROM students) AS students, (SELECT count(*) FROM attendance) AS attendance;"

title "Тест 1. Без токена (ожидается 401) и без права lab3 (ожидается 403)"
call $R --data-urlencode "group=ИБ-23" "${PERIOD[@]}"
call $R -H "Authorization: Bearer $(token viewer 'Viewer-2026!')" --data-urlencode "group=ИБ-23" "${PERIOD[@]}"

title "Тест 2. Несуществующая группа (ожидается 404) и неверный период (ожидается 422)"
call $R -H "$AUTH" --data-urlencode "group=XX-99" "${PERIOD[@]}"
call $R -H "$AUTH" --data-urlencode "group=ИБ-23" -d from_term=2026-1 -d to_term=2025-1

title "Тест 3. ОСНОВНОЙ СЦЕНАРИЙ: группа ИБ-23, семестры 2025-1 … 2026-1"
curl -sk -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИБ-23" "${PERIOD[@]}" > tests/logs/lab3_main.json
$SHOW lab3 < tests/logs/lab3_main.json

title "Тест 4. Спецдисциплина чужой кафедры не учитывается: курсы с признаком спецдисциплины в расписании ИБ-23 (Neo4j)"
docker exec neo4j cypher-shell -u neo4j -p password123 "
MATCH (g:Group {code: 'ИБ-23'})-[:SCHEDULED]->(:Lesson)-[:PART_OF]->(c:Course {special: true})-[:BELONGS_TO]->(d:Department)
MATCH (g)-[:BELONGS_TO]->(gd:Department)
RETURN DISTINCT c.code AS course, d.code AS course_department, gd.code AS group_department, d = gd AS counted;"

title "Тест 5. Период из одного семестра 2026-1: только курсы этого семестра"
curl -sk -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИБ-23" -d from_term=2026-1 -d to_term=2026-1 | $SHOW lab3 | sed -n '/>>> Отчёт/,$p' | head -8

title "Тест 6. Группа ИВТ-23 (кратко)"
curl -sk -G "$GW$R" -H "$AUTH" --data-urlencode "group=ИВТ-23" "${PERIOD[@]}" | $SHOW lab3 | sed -n '/>>> Отчёт/,$p' | head -8

title "Тест 7. Сверка с PostgreSQL прямым запросом для первого студента ИБ-23"
RB=$(python3 -c 'import json; print(json.load(open("tests/logs/lab3_main.json"))["students"][0]["student"]["record_book"])')
docker exec postgres psql -U admin -d university -c "
SELECT c.code, count(*) * 2 AS planned_hours, count(*) FILTER (WHERE a.attended) * 2 AS attended_hours
FROM attendance a JOIN schedule s ON s.id = a.schedule_id JOIN lessons l ON l.id = s.lesson_id
JOIN courses c ON c.id = l.course_id JOIN study_groups g ON g.id = s.group_id
WHERE a.record_book = '$RB' AND a.term IN ('2025-1', '2025-2', '2026-1') AND l.lesson_type = 'лекция'
  AND c.is_special_discipline AND c.department_id = g.department_id
GROUP BY c.code ORDER BY c.code;"

echo; echo "Журнал сохранён в tests/logs/lab3_log.txt"
