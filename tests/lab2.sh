#!/usr/bin/env bash
# Тестирование ЛР № 2. Запуск из корня проекта: bash tests/lab2.sh
set -eo pipefail
source "$(dirname "$0")/common.sh"
exec > >(tee tests/logs/lab2_log.txt) 2>&1
R=/api/v1/lab2/report

title "Тест 0. Контейнеры"
date '+Дата и время: %Y-%m-%d %H:%M:%S %Z'
docker compose ps -a --format 'table {{.Name}}\t{{.Status}}' lab2 gateway postgres neo4j mongo

title "Тест 1. Без токена (ожидается 401) и без права lab2 (ожидается 403)"
expect_http 401 $R -d study_year=3 -d semester=1
expect_http 403 $R -H "Authorization: Bearer $(token viewer 'Viewer-2026!')" -d study_year=3 -d semester=1

title "Тест 2. Неверный семестр 3 (ожидается 422)"
expect_http 422 $R -H "$AUTH" -d study_year=3 -d semester=3 | tail -n 1

title "Тест 3. ОСНОВНОЙ СЦЕНАРИЙ: 3-й год обучения, осенний семестр, лекции с требованиями к ТСО"
curl -fskS -G "$GW$R" -H "$AUTH" -d study_year=3 -d semester=1 > tests/logs/lab2_main.json
$SHOW lab2 < tests/logs/lab2_main.json

title "Тест 4. Тот же семестр, нужен «микрофон»"
curl -fskS -G "$GW$R" -H "$AUTH" -d study_year=3 -d semester=1 --data-urlencode "equipment=микрофон" | tee tests/logs/lab2_microphone.json | $SHOW lab2 | sed -n '/>>> Отчёт/,$p'

title "Тест 5. 4-й год обучения, осенний семестр (занятия КС-23 и ИВТ-23 на курсе ВТ-ПАПО)"
curl -fskS -G "$GW$R" -H "$AUTH" -d study_year=4 -d semester=1 | tee tests/logs/lab2_year4.json | $SHOW lab2 | sed -n '/>>> Отчёт/,$p'

title "Тест 6. 1-й год обучения — курсов нет (ожидается пустой отчёт)"
curl -fskS -G "$GW$R" -H "$AUTH" -d study_year=1 -d semester=1 | tee tests/logs/lab2_empty.json | $SHOW lab2 | sed -n '/>>> Отчёт/,$p'

title "Тест 7. Neo4j: требования к ТСО хранятся у лекций в графе; лекции без ТСО отбрасываются уже на шаге 1"
docker compose exec -T neo4j cypher-shell -u neo4j -p password123 "
MATCH (c:Course {study_year: 3, semester: 5})<-[:PART_OF]-(l:Lesson {kind: 'лекция'})
RETURN NOT toLower(l.tech_requirements) CONTAINS 'не требуются' AS has_equipment, count(l) AS lectures;"

title "Тест 8. Сверка всего отчёта с PostgreSQL и планы запросов"
for case in main microphone year4 empty; do
  docker compose exec -T lab2 python -c "$(cat tests/check_report.py)" < "tests/logs/lab2_${case}.json"
done

echo; echo "Журнал сохранён в tests/logs/lab2_log.txt"
