#!/usr/bin/env bash
# Тестирование ЛР № 2. Запуск из корня проекта: bash tests/lab2.sh
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab2_log.txt) 2>&1
R=/api/v1/lab2/report

title "Тест 0. Контейнеры"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Status}}' lab2 gateway postgres neo4j mongo

title "Тест 1. Без токена (ожидается 401) и без права lab2 (ожидается 403)"
call $R -d study_year=3 -d semester=1
call $R -H "Authorization: Bearer $(token viewer 'Viewer-2026!')" -d study_year=3 -d semester=1

title "Тест 2. Неверный семестр 3 (ожидается 422)"
call $R -H "$AUTH" -d study_year=3 -d semester=3 | tail -n 1

title "Тест 3. ОСНОВНОЙ СЦЕНАРИЙ: 3-й год обучения, осенний семестр, лекции с требованиями к ТСО"
curl -sk -G "$GW$R" -H "$AUTH" -d study_year=3 -d semester=1 > tests/logs/lab2_main.json
$SHOW lab2 < tests/logs/lab2_main.json

title "Тест 4. Тот же семестр, нужен «микрофон»"
curl -sk -G "$GW$R" -H "$AUTH" -d study_year=3 -d semester=1 --data-urlencode "equipment=микрофон" | $SHOW lab2 | sed -n '/>>> Отчёт/,$p'

title "Тест 5. 4-й год обучения, осенний семестр (поток КС-23 + ИВТ-23 на курсе ВТ-ПАПО)"
curl -sk -G "$GW$R" -H "$AUTH" -d study_year=4 -d semester=1 | $SHOW lab2 | sed -n '/>>> Отчёт/,$p'

title "Тест 6. 1-й год обучения — курсов нет (ожидается пустой отчёт)"
curl -sk -G "$GW$R" -H "$AUTH" -d study_year=1 -d semester=1 | $SHOW lab2 | sed -n '/>>> Отчёт/,$p'

title "Тест 7. Neo4j: требования к ТСО хранятся у лекций в графе; лекции без ТСО отбрасываются уже на шаге 1"
docker exec neo4j cypher-shell -u neo4j -p password123 "
MATCH (c:Course {study_year: 3, semester: 5})<-[:PART_OF]-(l:Lesson {kind: 'лекция'})
RETURN NOT toLower(l.tech_requirements) CONTAINS 'не требуются' AS has_equipment, count(l) AS lectures;"

title "Тест 8. Сверка: слушатели лекции «Реляционная модель» курса ВТ-БД в семестре 2025-1 (PostgreSQL)"
docker exec postgres psql -U admin -d university -c "
SELECT g.code AS group_code, count(st.*) AS students
FROM schedule s JOIN lessons l ON l.id = s.lesson_id JOIN courses c ON c.id = l.course_id
JOIN study_groups g ON g.id = s.group_id JOIN students st ON st.group_id = g.id
WHERE c.code = 'ВТ-БД' AND l.lesson_type = 'лекция' AND l.number = 1 AND s.session_date BETWEEN '2025-09-01' AND '2026-01-31'
GROUP BY g.code;"

echo; echo "Журнал сохранён в tests/logs/lab2_log.txt"
