# Проектирование архитектуры ПО — лабораторные работы

Реляционная модель учебного процесса и базовые хранилища взяты из принятых практических работ. В ЛР № 3 курс считается специальным для группы при совпадении `courses.department_id` и `study_groups.department_id`. В Neo4j обе связи `BELONGS_TO` должны вести к одному узлу кафедры. В `schema.sql` отдельного признака у курса нет.

| Работа | Назначение | Отчёт |
|---|---|---|
| 1 | Минимальная посещаемость лекций с заданным термином | [ЛР № 1](docs/Отчёт_ЛР1.docx) |
| 2 | Вместимость аудитории для занятий с техническими средствами | [ЛР № 2](docs/Отчёт_ЛР2.docx) |
| 3 | Программа, расписание и прослушанные часы по студентам группы | [ЛР № 3](docs/Отчёт_ЛР3.docx) |
| 4 | CDC из PostgreSQL в Elasticsearch и Redis | [ЛР № 4](docs/Отчёт_ЛР4.docx) |
| 5 | CDC в Neo4j и MongoDB, сборка документа группы | [ЛР № 5](docs/Отчёт_ЛР5.docx) |

## Запуск

Нужны Docker Compose v2, Bash и Python 3. Для нового клона в Linux или WSL создайте локальный `.env` с ключом шлюза. Команда сохраняет существующий файл.

```bash
if [ ! -e .env ]; then
  (umask 077
   echo 'COMPOSE_FILE=docker-compose.yml:docker-compose.labs.yml:docker-compose.lab4.yml'
   echo "JWT_SECRET=$(openssl rand -hex 32)") > .env
fi
docker compose up -d --build
docker compose ps -a
```

Базовый Compose использует каталоги `./data` и `./logs` на хосте. Сервисы должны иметь права записи в свои каталоги. В частности, Redis пишет в `logs/redis/redis.log`. Стенд использует учебные пароли и самоподписанный сертификат, запускать его следует в локальной сети.

**Данные ЛР № 1–3 пересоздаются загрузчиком при его запуске.** Для этих работ `docker-compose.labs.yml` разворачивает API Gateway, загрузчик и три сервиса. В PostgreSQL загружаются семестры 2025-1, 2025-2, 2026-1 со срезом на 31.10.2026.

После обновления схемы пересоберите сервисы и заново загрузите учебные данные ЛР № 1–3, чтобы удалить старый признак курса из подготовленных копий. Существующую базу `pg-cdc` подготовка автоматически не меняет в этой части. Если в ней остался прежний столбец, запросы ЛР № 3 его не используют.

**ЛР № 4–5 используют отдельный PostgreSQL** `pg-cdc` на порту 5433 с данными за 2025-2. Общий файл `docker-compose.lab4.yml` содержит Kafka, ZooKeeper, Schema Registry, Kafka Connect, Kafka UI, подготовку и два API. Приёмники из базового Compose общие, данные разделены по именам индексов, ключей, меток графа и баз MongoDB. Нормальное состояние `loader` и `lab4-setup` после запуска — `Exited (0)`.

При обновлении с предыдущей версии ЛР № 4 нужен флаг `--build` для новых плагинов. Повторный запуск `lab4-setup` сверяет все шесть конфигураций с Connect и сохраняет исходную БД. Изменения только в JSON можно применить командой `docker compose run --rm lab4-setup`. Конфигурации лежат в `lab4/connectors/`, расширения Java собираются в образе из `lab4/kafka-connect/`.

В старых индексах `attendance` и `department_specialties` могли остаться документы с идентификатором по смещению Kafka, а в Redis — пометки об удалении. Смена конфигурации не переписывает старые записи. Для проверки начального снимка используйте чистый учебный стенд с отдельными каталогами данных. При остановке существующего стенда команда `docker compose stop` сохраняет контейнеры с данными Kafka.

## API

[Swagger UI](https://localhost:8443/docs) · [Kafka UI](http://localhost:8080) · [Neo4j Browser](http://localhost:7474) (neo4j / password123).

| Метод | Параметры | Право |
|---|---|---|
| `POST /auth/token` | `{"username":"student","password":"Lab-Student!"}` | — |
| `GET /api/v1/lab1/report` | `phrase`, `from_term`, `to_term` (ГГГГ-1 / ГГГГ-2), `limit` | lab1 |
| `GET /api/v1/lab2/report` | `study_year` (1–6), `semester` (1/2), необязательный `equipment` | lab2 |
| `GET /api/v1/lab3/report` | `group`, `from_term`, `to_term` | lab3 |
| `GET /api/v1/lab4/status`, `POST /api/v1/lab4/check` | — | lab4 |
| `GET /api/v1/lab5/status`, `POST /api/v1/lab5/check` | — | lab5 |

Пользователь `student` с паролем `Lab-Student!` имеет права lab1–lab5. Пользователь `viewer` с паролем `Viewer-2026!` не имеет прав. Новый пользователь добавляется через `python3 services/add_user.py <логин> <пароль> [право ...]` с последующей пересборкой `docker compose up -d --build gateway`.

## Проверки и отчёты

```bash
bash tests/lab1.sh
bash tests/lab2.sh
bash tests/lab3.sh
bash tests/lab4.sh
bash tests/lab5.sh
```

Сценарии № 2–5 завершаются с ошибкой при расхождении проверяемых результатов. Журналы и полные ответы сохраняются в `tests/logs/`. Для № 2 и № 3 независимый SQL сверяет результаты шлюза, а PROFILE и EXPLAIN ANALYZE показывают планы. Для № 4 проверяются события Kafka, физическое удаление из Redis и Elasticsearch и составной ключ. Для № 5 сверяются связи и обе коллекции до и после перевода и удаления студента.

Для пересборки рисунков нужен Graphviz, для отчётов — `python-docx`. Отчёт собирается после успешного запуска соответствующего сценария.

```bash
for file in docs/diagrams/*.dot; do
  dot -Tpng "$file" -o "docs/$(basename "$file" .dot).png"
done
python3 docs/make_reports.py lab2 lab3 lab4 lab5
```

[Материалы к защите](docs/ЗАЩИТА.md) содержат обоснование запросов и модель CDC.
