# Гайд по показу ЛР №4–5 (через веб-интерфейсы)

Все изменения на демонстрации делаются **только в PostgreSQL** (через Adminer). Результат проверяем в Kafka UI и в веб-интерфейсе каждого хранилища.

## 0. Запуск стенда

Убедитесь, что `lab45.sh` и `docker-compose.ui.yml` лежат в корне проекта (рядом с `lab4.sh`), затем выполните:

```bash
bash lab45.sh reset
```

* `reset` — полная очистка и свежий запуск генератора (`lab4-setup`: схема БД, 1080 студентов, публикация `pub`, проверка `wal2json`, регистрация **7 коннекторов**). Дождаться строки `Подготовка ЛР № 4–5 завершена` и списка адресов.
* Запуск без очистки данных: `bash lab45.sh up`.
* Быстрая проверка состояния контейнеров и коннекторов: `bash lab45.sh status`.

## 1. Адреса (открыть вкладки заранее)

| Сервис | Адрес | Вход / куда зайти |
| --- | --- | --- |
| Kafka UI | http://localhost:8080 | кластер `lab4` |
| Kafka Connect REST | http://localhost:8083/connectors?expand=status | JSON со статусами |
| PostgreSQL (Adminer) | http://localhost:8082/?pgsql=pg-cdc&username=admin&db=university | пароль `admin123` |
| Elasticsearch (Elasticvue) | http://localhost:8086 | Add cluster → `http://localhost:9200` |
| Redis (Redis Commander) | http://localhost:8085 | — |
| Neo4j Browser | http://localhost:7474 | `neo4j` / `password123`, `bolt://localhost:7687` |
| MongoDB (Mongo Express) | http://localhost:8084 | база `university_cdc` |

SQL-запросы вставлять в Adminer: левое меню **«SQL-запрос»** → вставить → **«Выполнить»**.

## 2. Показать конфигурацию и подготовку CDC

1. **Коннекторы в Kafka UI:** открыть **Kafka Connect** → `connect` → показать все **7 коннекторов** в статусе `RUNNING` (вкладка **Config**):
   * `postgres-source` (Debezium PostgreSQL Source)
   * `elasticsearch-sink` (все 11 топиков)
   * `redis-sink` (только `students`)
   * `neo4j-sink` (6 таблиц графа)
   * `mongo-students-sink` (плоские карточки студентов, штатный `PostgresHandler`)
   * `mongo-groups-sink` (группы со студентами, кастомный `lab.GroupHandler`)
   * `mongo-structure-sink` (иерархия вузов, институтов и кафедр, кастомный `lab.OrgHandler`)
2. **То же через REST API в браузере:**
   * конфиги: `http://localhost:8083/connectors/mongo-structure-sink/config` (подставлять имя любого коннектора);
   * установленные плагины: `http://localhost:8083/connector-plugins`.
3. **Настройки PostgreSQL** (Adminer → SQL-запрос):

```sql
SHOW wal_level;
SELECT pubname, puballtables, pubviaroot FROM pg_publication;
SELECT slot_name, plugin, active FROM pg_replication_slots;
```

4. **Подтверждение работы `wal2json`** (в терминале — показывает JSON-событие из временного слота `wal2json_check`):

```bash
bash lab45.sh logs lab4-setup | grep wal2json
```

5. **Файлы для показа в редакторе (если спросит преподаватель):**
   * `lab4/postgres/Dockerfile` и `lab4/postgres/postgresql.conf` — установка `wal2json` и `wal_level = logical`;
   * `docker-compose.lab4.yml` — инфраструктура CDC;
   * `lab4/connectors/*.json` — конфиги всех 7 коннекторов;
   * `lab4/kafka-connect/OrgHandler.java` — сборка 3 таблиц в один вложенный документ MongoDB (`universities → institutes[] → departments[]`);
   * `lab4/kafka-connect/GroupHandler.java` — сборка `study_groups` + `students` и перенос студента между группами;
   * `lab4/kafka-connect/StudentRedisSink.java` — обработка `DEL` в Redis по tombstone;
   * `lab4/kafka-connect/CompositeKey.java` — составные ключи для Elasticsearch.

## 3. Шпаргалка по вопросам преподавателя

* **Что делает Kafka Connect?** Отдельный контейнер `kafka-connect`, который переносит данные между Kafka и внешними БД по JSON-конфигам через REST API (`:8083`). Состояние хранится в служебных топиках `_connect-configs`, `_connect-offsets`, `_connect-status`.
* **Source vs Sink:** Source (`postgres-source`) читает WAL PostgreSQL через `pgoutput` и слот `debezium`, публикуя 11 топиков `cdc.public.<таблица>`. Sink-коннекторы независимо читают нужные им топики и пишут в приёмники.
* **Формат событий:** Avro со схемами в Schema Registry. В конверте есть `before`, `after` и `op` (`r` — начальный снимок, `c` — создание, `u` — обновление, `d` — удаление). После `op = d` идёт tombstone (ключ есть, `value = null`).
* **Как подтвердить, что всё доставлено?** В Kafka UI → **Consumers** у всех групп `connect-<имя коннектора>` значение **lag = 0**.
* **Как в MongoDB собирается «массив в массиве» в один объект (`OrgHandler`)?** Все три топика (`universities`, `institutes`, `departments`) обновляют один документ `_id: "structure"` атомарным конвейером из двух шагов: сначала строка обновляется/удаляется в плоском буфере `source.<таблица>` по `id`, затем шаг `REBUILD` через вложенные `$map`, `$filter` и `$mergeObjects` пересобирает дерево `universities → institutes[] → departments[]`. Это защищает от любого порядка прихода событий, дублей и автоматически обрабатывает перенос института в другой университет.

## 4. Исходное состояние (сверка до изменений)

PostgreSQL (Adminer):

```sql
SELECT (SELECT count(*) FROM universities) universities,
       (SELECT count(*) FROM institutes) institutes,
       (SELECT count(*) FROM departments) departments,
       (SELECT count(*) FROM study_groups) groups,
       (SELECT count(*) FROM students) students;
```

Ожидается: **2 / 3 / 4 / 36 / 1080**. Сравнить в интерфейсах:

| Хранилище | Что открыть | Ожидается |
| --- | --- | --- |
| Kafka UI | Topics → `cdc.public.students` → **Messages** (`op = r`, `after` заполнено) | 1080 сообщений |
| Elasticvue | Indices → `cdc.public.students` | 1080 документов |
| Redis Commander | Поиск по префиксу `cdc-student-` | 1080 ключей |
| Neo4j Browser | `MATCH (n) WHERE any(l IN labels(n) WHERE l STARTS WITH 'Cdc') RETURN labels(n)[0] AS label, count(*)` | `CdcStudent`: 1080, `CdcGroup`: 36, `CdcDepartment`: 4 |
| Mongo Express | `university_cdc` → `students`, `groups`, `structure` | `students`: 1080, `groups`: 36, `structure`: **1 документ** (`_id: "structure"`, 2 вуза → 3 инст. → 4 каф.) |

---

## 5. Сценарий A — студент (проверка сразу всех 4 БД)

Показывает Create, Update поля, Update связи (перевод в другой вуз) и Delete.

**A1. Создать студента `DEMO001` в вузе «Технополис»** (Adminer):

```sql
INSERT INTO students (record_book, group_id, last_name, first_name, middle_name, birth_date, email)
SELECT 'DEMO001', min(g.id), 'Демо', 'Студент', 'Иванович', '2005-05-05', 'demo001@study.ru'
FROM study_groups g
JOIN departments d ON d.id = g.department_id
JOIN institutes i ON i.id = d.institute_id
JOIN universities u ON u.id = i.university_id
WHERE u.short_name = 'Технополис';
```

**A2. Изменить email** (проверка `op = u`):

```sql
UPDATE students SET email = 'demo001-new@study.ru' WHERE record_book = 'DEMO001';
```

**A3. Перевести студента в университет ГУЦЭ** (в Neo4j перецепится связь `MEMBER_OF`, в MongoDB `groups` студент переедет из одного документа группы в другой благодаря `REPLICA IDENTITY FULL`):

```sql
UPDATE students SET group_id = (
  SELECT min(g.id) FROM study_groups g
  JOIN departments d ON d.id = g.department_id
  JOIN institutes i ON i.id = d.institute_id
  JOIN universities u ON u.id = i.university_id
  WHERE u.short_name = 'ГУЦЭ'
) WHERE record_book = 'DEMO001';
```

**A4. Удалить студента** (в Redis ключ удаляется по tombstone, в остальных БД запись/узел исчезают):

```sql
DELETE FROM students WHERE record_book = 'DEMO001';
```

**Где проверять после каждого шага A1–A4:**

| Где | Что сделать / выполнить |
| --- | --- |
| Adminer | `SELECT s.record_book, s.email, g.code AS grp, u.short_name AS university FROM students s JOIN study_groups g ON g.id = s.group_id JOIN departments d ON d.id = g.department_id JOIN institutes i ON i.id = d.institute_id JOIN universities u ON u.id = i.university_id WHERE s.record_book = 'DEMO001';` |
| Kafka UI | Topics → `cdc.public.students` → Messages → поиск `DEMO001` (смотреть `op`: `c` / `u` / `d` + tombstone) |
| Redis Commander | Ключ `cdc-student-DEMO001` (обновить страницу — виден JSON, смена email, затем удаление ключа) |
| Elasticvue | Индекс `cdc.public.students` → поиск `DEMO001` |
| Neo4j Browser | `MATCH (s:CdcStudent {record_book:'DEMO001'}) OPTIONAL MATCH (s)-[m:MEMBER_OF]->(g:CdcGroup) RETURN s, m, g` |
| Mongo Express | `students` → Advanced → `{"_id.record_book": "DEMO001"}`<br>`groups` → Advanced → `{"students.DEMO001": {"$exists": true}}` |

---

## 6. Сценарий B — Neo4j: связи расписания и лекции

Счётчики до и после в Neo4j Browser:

```cypher
MATCH (l:CdcLesson) RETURN count(l) AS lessons;
MATCH ()-[s:CDC_SCHEDULED]->() RETURN count(s) AS schedule;
```

**B1. Добавить строку расписания** (Adminer):

```sql
INSERT INTO schedule (group_id, lesson_id, session_date, room)
SELECT (SELECT min(id) FROM study_groups), (SELECT min(id) FROM lessons), '2026-12-21', 'DEMO-101';
```

Проверить в Neo4j Browser — появилась связь `CDC_SCHEDULED`:

```cypher
MATCH (g:CdcGroup)-[s:CDC_SCHEDULED]->(l:CdcLesson) WHERE s.room = 'DEMO-101' RETURN g, s, l
```

**B2. Удалить строку расписания** — связь исчезла, узлы `CdcGroup` и `CdcLesson` остались:

```sql
DELETE FROM schedule WHERE room = 'DEMO-101';
```

**B3. Удалить лекцию целиком** (сначала зависимые записи, потом лекцию). В Neo4j уменьшатся оба счётчика (`lessons` и `schedule`):

```sql
BEGIN;
DELETE FROM attendance WHERE schedule_id IN (SELECT id FROM schedule WHERE lesson_id = (SELECT min(id) FROM lessons WHERE lesson_type = 'лекция'));
DELETE FROM schedule WHERE lesson_id = (SELECT min(id) FROM lessons WHERE lesson_type = 'лекция');
DELETE FROM lessons WHERE id = (SELECT min(id) FROM lessons WHERE lesson_type = 'лекция');
COMMIT;
```

---

## 7. Сценарий C — иерархия в MongoDB (`structure`): перенос и удаление

**C1. Перенести институт ИКБ (вместе с кафедрой ЗИ) из «Технополиса» в «ГУЦЭ»:**

```sql
UPDATE institutes
SET university_id = (SELECT id FROM universities WHERE short_name = 'ГУЦЭ')
WHERE short_name = 'ИКБ';

SELECT u.short_name AS university, i.short_name AS institute, d.code AS department
FROM institutes i
JOIN universities u ON u.id = i.university_id
JOIN departments d ON d.institute_id = i.id
ORDER BY 1, 2;
```

**Где смотреть результат C1:**
* **Mongo Express** → `university_cdc` → `structure` → открыть документ `_id: "structure"`: в массиве `universities` у «Технополиса» остался только ИИТ, а в массиве `institutes` у «ГУЦЭ» появился **ИКБ вместе со вложенной кафедрой ЗИ**.
* **Elasticvue** → индекс `cdc.public.institutes` → у ИКБ изменился `university_id`.
* **Kafka UI** → топик `cdc.public.institutes` → событие `op = u`.

**C2. Удалить институт ИКН со всеми зависимыми записями** *(выполнять в самом конце показа: удаляется четверть базы, доставка занимает до минуты)*:

```sql
BEGIN;
CREATE TEMP TABLE tg ON COMMIT DROP AS
  SELECT g.id FROM study_groups g JOIN departments d ON d.id = g.department_id JOIN institutes i ON i.id = d.institute_id WHERE i.short_name = 'ИКН';
CREATE TEMP TABLE td ON COMMIT DROP AS
  SELECT d.id FROM departments d JOIN institutes i ON i.id = d.institute_id WHERE i.short_name = 'ИКН';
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

**Ожидается после C2:**

| Где | Было → стало |
| --- | --- |
| PostgreSQL (запрос из раздела 4) | институтов 3 → 2, кафедр 4 → 3, групп 36 → 27, студентов 1080 → 810 |
| Mongo Express (`structure`) | в документе `_id: "structure"` исчез ИКН с кафедрой КС (осталось 2 института и 3 кафедры) |
| Mongo Express (`groups`, `students`) | `groups`: 36 → 27, `students`: 1080 → 810 |
| Redis Commander | `cdc-student-*`: 1080 → 810 ключей |
| Neo4j Browser | `CdcStudent`: 810, `CdcGroup`: 27, `CdcDepartment`: 3 |
| Elasticvue | `cdc.public.institutes`: 3 → 2, `cdc.public.students`: 1080 → 810 |
| Kafka UI | в топиках `cdc.public.*` появились сообщения `op = d` и tombstones |

*(Лёгкий вариант вместо C2, если не хочется ждать каскадное удаление: создать тестовую кафедру `INSERT INTO departments (institute_id, code, name) VALUES ((SELECT min(id) FROM institutes), 'ТЕСТ', 'Тестовая кафедра');`, перенести её в другой институт `UPDATE departments SET institute_id = (SELECT max(id) FROM institutes) WHERE code = 'ТЕСТ';` и удалить `DELETE FROM departments WHERE code = 'ТЕСТ';` — изменения мгновенно видны в MongoDB `structure`, Neo4j `CdcDepartment` и Elasticsearch.)*

---
