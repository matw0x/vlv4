# Гайд по показу ЛР №4–5 (через веб-интерфейсы)

Все изменения делаются **только в PostgreSQL** (Adminer). Результат смотрим в Kafka UI и в веб-интерфейсе каждого хранилища.

## 0. Запуск

Положите `lab45.sh` и `docker-compose.ui.yml` в корень проекта (рядом с `lab4.sh`), затем:

```bash
bash lab45.sh reset
```

`reset` = полная очистка + генератор (скрипт `lab4-setup`: схема, 1080 студентов, публикация `pub`, 6 коннекторов). Ждать строку «Подготовка ЛР № 4–5 завершена» и список адресов. Без очистки: `bash lab45.sh up`. Состояние: `bash lab45.sh status`.

## 1. Адреса (открыть вкладки заранее)

| Что | Куда зайти | Вход |
| --- | --- | --- |
| Kafka UI | http://localhost:8080 | — |
| Kafka Connect (конфиги) | http://localhost:8083/connectors?expand=status | — |
| PostgreSQL (Adminer) | http://localhost:8082/?pgsql=pg-cdc&username=admin&db=university | пароль `admin123` |
| Elasticsearch (Elasticvue) | http://localhost:8086 → Add cluster → `http://localhost:9200` | — |
| Redis (Redis Commander) | http://localhost:8085 | — |
| Neo4j Browser | http://localhost:7474 | `neo4j` / `password123`, адрес `bolt://localhost:7687` |
| MongoDB (Mongo Express) | http://localhost:8084 → база `university_cdc` | — |

SQL вставлять в Adminer: левое меню **«SQL-запрос»** → вставить → **«Выполнить»**.

## 2. Показать конфигурацию

1. Kafka UI → **Kafka Connect** → `connect` → по очереди 6 коннекторов, вкладка **Config**, статус **RUNNING**: `postgres-source`, `elasticsearch-sink`, `redis-sink`, `neo4j-sink`, `mongo-students-sink`, `mongo-groups-sink`.
2. То же в браузере: `http://localhost:8083/connectors/redis-sink/config` (подставлять имя коннектора).
3. Установленные плагины: `http://localhost:8083/connector-plugins` (Debezium, Elasticsearch, Redis, Neo4j, MongoDB).
4. PostgreSQL (Adminer → SQL-запрос):

```sql
SHOW wal_level;
SELECT pubname, puballtables FROM pg_publication;
SELECT slot_name, plugin, active FROM pg_replication_slots;
```

5. Файлы для показа в редакторе: `lab4/postgres/postgresql.conf`, `lab4/postgres/Dockerfile` (wal2json), `docker-compose.lab4.yml`, `lab4/connectors/*.json`, `lab4/kafka-connect/GroupHandler.java` (Mongo, `CdcHandler`), `StudentRedisSink.java` (удаление в Redis).

## 3. Kafka Connect — что ответить преподавателю

- Kafka Connect — отдельный сервис (контейнер `kafka-connect`), который гоняет данные между Kafka и внешними системами **без написания кода**: коннекторы настраиваются JSON-конфигом через REST (порт 8083).
- **Source**-коннектор читает внешнюю систему и пишет в Kafka: у нас Debezium читает WAL PostgreSQL (`pgoutput`, слот `debezium`) и создаёт топики `cdc.public.<таблица>`.
- **Sink**-коннекторы читают топики и пишут в хранилища: Elasticsearch (все топики), Redis (только `students`), Neo4j (таблицы графа), MongoDB (`students` и `groups`).
- Формат сообщений — Avro, схемы хранятся в Schema Registry. Сообщение содержит `before`, `after`, `op` (`c` / `u` / `d` / `r` — snapshot). При удалении за `op=d` идёт tombstone (value = null).
- Состояние самого Connect хранится в служебных топиках `_connect-configs`, `_connect-offsets`, `_connect-status` — их видно в Kafka UI → Topics.
- Доставку подтверждает **lag = 0** у групп `connect-<имя коннектора>`: Kafka UI → **Consumers**.

## 4. Исходное состояние

PostgreSQL (Adminer):

```sql
SELECT (SELECT count(*) FROM universities) universities, (SELECT count(*) FROM institutes) institutes,
       (SELECT count(*) FROM departments) departments, (SELECT count(*) FROM study_groups) groups,
       (SELECT count(*) FROM students) students;
```

Ожидается: 2 / 3 / 4 / 36 / 1080. Сравнить:

| Где | Что открыть | Ожидается |
| --- | --- | --- |
| Kafka UI | Topics → `cdc.public.students` → **Messages** (первое сообщение `op = r`, `after` заполнено) | 1080 сообщений |
| Elasticvue | Indices → `cdc.public.students` | 1080 документов |
| Redis Commander | ключи `cdc-student-*` (поиск по `cdc-student-`) | по ключу на студента |
| Neo4j Browser | `MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'Cdc') RETURN labels(n)[0] AS label, count(*)` | CdcStudent 1080, CdcGroup 36, CdcDepartment 4 |
| Mongo Express | `university_cdc` → `students`, `groups` | 1080 и 36 документов |

## 5. Сценарий A — студент: создать, изменить, перевести в другой университет, удалить

**A1. Создать** (Adminer):

```sql
INSERT INTO students (record_book, group_id, last_name, first_name, middle_name, birth_date, email)
SELECT 'DEMO001', min(g.id), 'Демо', 'Студент', 'Иванович', '2005-05-05', 'demo001@study.ru'
FROM study_groups g JOIN departments d ON d.id = g.department_id JOIN institutes i ON i.id = d.institute_id
JOIN universities u ON u.id = i.university_id WHERE u.short_name = 'Технополис';
```

Где смотреть (одно и то же после каждого шага A1–A4):

| Где | Действие |
| --- | --- |
| Adminer (источник) | `SELECT s.record_book, s.email, g.code AS grp, u.short_name AS university FROM students s JOIN study_groups g ON g.id = s.group_id JOIN departments d ON d.id = g.department_id JOIN institutes i ON i.id = d.institute_id JOIN universities u ON u.id = i.university_id WHERE s.record_book = 'DEMO001';` |
| Kafka UI | Topics → `cdc.public.students` → Messages → в поиске `DEMO001` (смотреть `op`: c / u / d) |
| Redis Commander | ключ `cdc-student-DEMO001` (значение — JSON карточки; обновить страницу) |
| Elasticvue | индекс `cdc.public.students` → поиск `DEMO001` |
| Neo4j Browser | `MATCH (s:CdcStudent {record_book:'DEMO001'}) OPTIONAL MATCH (s)-[m:MEMBER_OF]->(g:CdcGroup) RETURN s, m, g` — на графе видно, в какой группе студент |
| Mongo Express | `groups` → Advanced → `{"students.DEMO001": {"$exists": true}}` (группа, где студент сейчас) и `students` → Advanced → `{"_id.record_book": "DEMO001"}` |

**A2. Изменить** (в Redis и ES сменится email, в Kafka UI `op = u`):

```sql
UPDATE students SET email = 'demo001-new@study.ru' WHERE record_book = 'DEMO001';
```

**A3. Перевести в университет ГУЦЭ** (в Neo4j связь `MEMBER_OF` на новую группу, в Mongo студент ушёл из старого документа группы в новый):

```sql
UPDATE students SET group_id = (
  SELECT min(g.id) FROM study_groups g JOIN departments d ON d.id = g.department_id
  JOIN institutes i ON i.id = d.institute_id JOIN universities u ON u.id = i.university_id
  WHERE u.short_name = 'ГУЦЭ') WHERE record_book = 'DEMO001';
```

**A4. Удалить** (ключ в Redis исчезает, документ в ES, узел в Neo4j и записи в Mongo удалены; в Kafka UI `op = d` и tombstone):

```sql
DELETE FROM students WHERE record_book = 'DEMO001';
```

## 6. Сценарий B — Neo4j: лекции и расписание

Neo4j Browser, счётчики до и после:

```cypher
MATCH (l:CdcLesson) RETURN count(l) AS lessons;
MATCH ()-[s:CDC_SCHEDULED]->() RETURN count(s) AS schedule;
```

**B1. Создать строку расписания** (Adminer):

```sql
INSERT INTO schedule (group_id, lesson_id, session_date, room)
SELECT (SELECT min(id) FROM study_groups), (SELECT min(id) FROM lessons), '2026-12-21', 'DEMO-101';
```

Neo4j Browser — появилась связь:

```cypher
MATCH (g:CdcGroup)-[s:CDC_SCHEDULED]->(l:CdcLesson) WHERE s.room = 'DEMO-101' RETURN g, s, l
```

**B2. Удалить строку расписания** — связь исчезла, узлы остались:

```sql
DELETE FROM schedule WHERE room = 'DEMO-101';
```

**B3. Удалить лекцию целиком** (в PostgreSQL сначала зависимые записи, потом само занятие). Числа `lessons` и `schedule` в Neo4j уменьшатся:

```sql
BEGIN;
DELETE FROM attendance WHERE schedule_id IN (SELECT id FROM schedule WHERE lesson_id = (SELECT min(id) FROM lessons WHERE lesson_type = 'лекция'));
DELETE FROM schedule WHERE lesson_id = (SELECT min(id) FROM lessons WHERE lesson_type = 'лекция');
DELETE FROM lessons WHERE id = (SELECT min(id) FROM lessons WHERE lesson_type = 'лекция');
COMMIT;
```

## 7. Сценарий C — институт: перенос и удаление

**C1. Перенести институт ИКБ (вместе с кафедрой ЗИ) из Технополиса в ГУЦЭ:**

```sql
UPDATE institutes SET university_id = (SELECT id FROM universities WHERE short_name = 'ГУЦЭ') WHERE short_name = 'ИКБ';
SELECT u.short_name AS university, i.short_name AS institute, d.code AS department
FROM institutes i JOIN universities u ON u.id = i.university_id JOIN departments d ON d.institute_id = i.id ORDER BY 1, 2;
```

Elasticvue → индекс `cdc.public.institutes` → у ИКБ изменился `university_id`; Kafka UI → `cdc.public.institutes` → `op = u`.

> **Пояснение для преподавателя.** Mongo и Neo4j подписаны только на таблицы своих агрегатов (группы и студенты в Mongo, граф связей в Neo4j), топики `institutes` и `universities` им не нужны. Перенос института виден в PostgreSQL, Kafka и Elasticsearch (в ES идут все топики). Перенос студента между университетами (A3) виден во всех хранилищах.

**C2. Удалить институт ИКН со всеми зависимыми записями.** Внешние ключи без `ON DELETE CASCADE`, поэтому связи удаляются в PostgreSQL от листьев к корню, одной транзакцией. Событий много (в том числе `attendance`), подождать до минуты:

```sql
BEGIN;
CREATE TEMP TABLE tg ON COMMIT DROP AS SELECT g.id FROM study_groups g JOIN departments d ON d.id = g.department_id JOIN institutes i ON i.id = d.institute_id WHERE i.short_name = 'ИКН';
CREATE TEMP TABLE td ON COMMIT DROP AS SELECT d.id FROM departments d JOIN institutes i ON i.id = d.institute_id WHERE i.short_name = 'ИКН';
DELETE FROM attendance WHERE record_book IN (SELECT record_book FROM students WHERE group_id IN (SELECT id FROM tg));
DELETE FROM attendance WHERE schedule_id IN (SELECT id FROM schedule WHERE group_id IN (SELECT id FROM tg));
DELETE FROM schedule WHERE group_id IN (SELECT id FROM tg);
DELETE FROM students WHERE group_id IN (SELECT id FROM tg);
DELETE FROM study_groups WHERE id IN (SELECT id FROM tg);
DELETE FROM department_specialties WHERE department_id IN (SELECT id FROM td);
DELETE FROM lessons WHERE course_id IN (SELECT id FROM courses WHERE department_id IN (SELECT id FROM td));
DELETE FROM courses WHERE department_id IN (SELECT id FROM td);
DELETE FROM departments WHERE id IN (SELECT id FROM td);
DELETE FROM institutes WHERE short_name = 'ИКН';
COMMIT;
```

Ожидается после удаления:

| Где | Было → стало |
| --- | --- |
| PostgreSQL (запрос из раздела 4) | институтов 3 → 2, кафедр 4 → 3, групп 36 → 27, студентов 1080 → 810 |
| Redis Commander | `cdc-student-*`: 1080 → 810 ключей |
| Neo4j Browser | запрос счётчиков из раздела 4: CdcStudent 810, CdcGroup 27, CdcDepartment 3 |
| Mongo Express | `groups` 36 → 27, `students` 1080 → 810 |
| Elasticvue | `cdc.public.institutes` 3 → 2, `cdc.public.students` 1080 → 810 |
| Kafka UI | в топиках `cdc.public.*` появились сообщения `op = d` |

Если нужен лёгкий вариант без каскада: создать пустой институт и кафедру (`INSERT INTO institutes ...`, `INSERT INTO departments ...`), перенести (`UPDATE`) и удалить (`DELETE`). Кафедра при этом создаётся и удаляется ещё и в Neo4j (`CdcDepartment`).

## 8. Если что-то не работает

| Симптом | Что делать |
| --- | --- |
| Neo4j Browser не открывается | `bash lab45.sh status`: контейнер `neo4j` должен быть Up (healthy), старт до минуты. Отдельный стенд `lab4.sh` Neo4j и Mongo не запускает — только `lab45.sh`. |
| Порт занят | `lab45.sh` сам останавливает старый стенд `lab4.sh`. Остальное: `docker ps` и остановить лишнее. |
| «container name already in use» | `docker rm -f redis mongo neo4j elasticsearch postgres` и повторить `bash lab45.sh up` |
| Коннектор FAILED | Kafka UI → Kafka Connect → коннектор → **Restart all tasks**, либо `bash lab45.sh logs --tail=50 kafka-connect` |
| `pg-cdc` падает: `unrecognized configuration parameter "output_plugin_libraries"` | удалить эту строку из `lab4/postgres/postgresql.conf` (wal2json подключается по имени слота) и `bash lab45.sh reset` |
| Elasticvue не подключается | открыть `http://localhost:9200/_cat/indices?v` в браузере; если открывается — Elasticvue: Add cluster без авторизации |
| Изменения не видны | подождать 1–5 секунд, обновить страницу интерфейса; смотреть lag у `connect-*` в Kafka UI → Consumers |
