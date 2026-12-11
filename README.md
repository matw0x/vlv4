# Проектирование архитектуры ПО — лабораторные работы

Практические работы (приняты, не изменяются): `docker-compose.yml` — ПР № 1, `schema.sql` — ПР № 3.

```
docker-compose.yml        ПР № 1: пять хранилищ (данные — ./data, журналы — ./logs)
schema.sql                ПР № 3: реляционная модель «Учебный процесс»
docker-compose.labs.yml   ЛР № 1–3 и API Gateway (поверх ПР № 1)
docker-compose.lab4.yml   ЛР № 4: PostgreSQL с CDC, Kafka, Schema Registry, Kafka Connect, Kafka UI
.env                      JWT_SECRET и список compose-файлов (COMPOSE_FILE)

services/                 все Python-сервисы, один Docker-образ
  common.py               константы и вспомогательные функции (без бизнес-логики)
  catalog.py              справочные данные для наполнения
  loader.py               наполнение PostgreSQL по schema.sql и представления в ES, Neo4j, MongoDB, Redis
  lab1.py … lab4.py       сервисы лабораторных работ
  lab4_setup.py           ЛР № 4: схема и данные в pg-cdc, wal2json, публикация, регистрация коннекторов
  gateway.py              API Gateway: JWT, HTTPS, вызов сервисов ЛР
  users.json, add_user.py пользователи шлюза
lab4/                     ЛР № 4: Dockerfile PostgreSQL (wal2json), postgresql.conf, Kafka Connect, коннекторы
tests/labN.sh             сценарии тестирования, журналы -> tests/logs/
docs/                     отчёты, диаграммы, материалы к защите
```

## Запуск
```bash
docker compose up -d --build          # все файлы из COMPOSE_FILE в .env
```
Только хранилища ПР № 1: `docker compose -f docker-compose.yml up -d`.

## Тестирование
```bash
bash tests/lab1.sh
bash tests/lab2.sh
bash tests/lab3.sh
bash tests/lab4.sh
```

## API (https://localhost:8443/docs)
| Метод | Параметры | Право |
|---|---|---|
| `POST /auth/token` | `{"username", "password"}` | — |
| `GET /api/v1/lab1/report` | `phrase`, `from_term`, `to_term` (ГГГГ-1 / ГГГГ-2), `limit` | lab1 |
| `GET /api/v1/lab2/report` | `study_year` (1–6), `semester` (1/2), `equipment` | lab2 |
| `GET /api/v1/lab3/report` | `group`, `from_term`, `to_term` | lab3 |
| `GET /api/v1/lab4/status`, `POST /api/v1/lab4/check` | — | lab4 |

| Пользователь | Пароль | Права |
|---|---|---|
| student | Lab-Student! | lab1 lab2 lab3 lab4 |
| viewer | Viewer-2026! | — |

Новый пользователь шлюза: `python3 services/add_user.py <логин> <пароль> [право ...]`, затем `docker compose up -d --build gateway`.

Стенд ЛР № 4 с нуля (Kafka хранит данные внутри контейнеров):
```bash
docker compose rm -sf pg-cdc zookeeper broker schema-registry kafka-connect kafka-ui lab4-setup lab4 && docker compose up -d
```
Отчёты: `python3 docs/make_reports.py` (нужен пакет python-docx) после прогона тестов.

Kafka UI (ЛР № 4): http://localhost:8080. Neo4j Browser: http://localhost:7474 (neo4j / password123).
