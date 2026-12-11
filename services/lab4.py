"""
ЛР № 4. Проверка доставки изменений по CDC: PostgreSQL (pg-cdc) -> Debezium -> Kafka -> Elasticsearch и Redis.

  GET  /status — состояние коннекторов Kafka Connect и их задач;
  POST /check  — создать, изменить и удалить тестового студента в PostgreSQL и после каждой операции дождаться,
                 пока изменение появится в Elasticsearch (индекс cdc.public.students) и в Redis (ключ cdc-student-<зачётка>).

Удаление: Elasticsearch Sink удаляет документ. Redis Sink (stream-reactor) в режиме кэша не выполняет DEL,
поэтому Debezium передаёт удаление «мягко» — последним значением с пометкой "__deleted": "true".
"""
import httpx
import psycopg
import redis
from elasticsearch import Elasticsearch
from fastapi import FastAPI

from common import (CDC_ES_INDEX, CDC_REDIS_PREFIX, CDC_TEST_STUDENT, CDC_WAIT_SECONDS, ES_URL, KAFKA_CONNECT_URL,
                    PG_CDC_DSN, REDIS_URL, Trace, wait_until)

es = Elasticsearch(ES_URL)
rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
app = FastAPI(title="ЛР № 4")

RB = CDC_TEST_STUDENT
OPERATIONS = [   # (операция, SQL, что должно оказаться в хранилищах: None — запись удалена)
    ("Create", "INSERT INTO students VALUES (%(rb)s, (SELECT min(id) FROM study_groups), 'Тестов', 'Пётр', 'Иванович', "
               "'2005-05-05', 'cdc-test@study.ru')", "cdc-test@study.ru"),
    ("Update", "UPDATE students SET email = 'cdc-updated@study.ru' WHERE record_book = %(rb)s", "cdc-updated@study.ru"),
    ("Delete", "DELETE FROM students WHERE record_book = %(rb)s", None),
]


def es_email():
    doc = es.options(ignore_status=404).get(index=CDC_ES_INDEX, id=RB)
    return doc["_source"]["email"] if doc.get("found") else None


def redis_value():
    return rds.get(CDC_REDIS_PREFIX + RB)


def redis_matches(expected):
    """В Redis ожидаемый e-mail; для удаления (expected=None) — ключа нет или он помечен __deleted = true."""
    value = redis_value() or ""
    deleted = value == "" or '"__deleted":"true"' in value
    return deleted if expected is None else (expected in value and not deleted)


@app.get("/status")
def status():
    connectors = httpx.get(f"{KAFKA_CONNECT_URL}/connectors", params={"expand": "status"}).json()
    return {name: {"connector": c["status"]["connector"]["state"], "tasks": [t["state"] for t in c["status"]["tasks"]],
                   "type": c["status"]["type"]}
            for name, c in connectors.items()}


@app.post("/check")
def check():
    trace = Trace()
    with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
        conn.execute("DELETE FROM students WHERE record_book = %(rb)s", {"rb": RB})   # остаток прошлой проверки
        for operation, sql, expected in OPERATIONS:
            trace.start()
            conn.execute(sql, {"rb": RB})
            row = conn.execute("SELECT * FROM students WHERE record_book = %(rb)s", {"rb": RB}).fetchone()

            # ждём, пока изменение окажется и в Elasticsearch, и в Redis (время — от выполнения SQL)
            _, seconds = wait_until(lambda: es_email() == expected and redis_matches(expected), CDC_WAIT_SECONDS)
            trace.add(operation, {"sql": sql.replace("%(rb)s", f"'{RB}'"), "postgresql_row": row}, {
                "seconds": seconds,
                "elasticsearch": {"delivered": es_email() == expected, "email": es_email()},
                "redis": {"delivered": redis_matches(expected), "value": redis_value()},
            })
    return {"student": RB, "all_delivered": all(s["result"][store]["delivered"] for s in trace for store in ("elasticsearch", "redis")),
            "trace": trace}
