"""Сверка приёмников ЛР № 4 после начального снимка или повторного запуска."""
import json

import psycopg
from psycopg import sql

from common import CDC_REDIS_PREFIX, PG_CDC_DSN, wait_until
from lab4 import es, rds

with psycopg.connect(PG_CDC_DSN) as conn:
    tables = conn.execute("SELECT tablename FROM pg_publication_tables WHERE pubname='pub' ORDER BY tablename").fetchall()
    counts = {"cdc.public." + name: conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name))).fetchone()[0]
              for name, in tables}
    students = dict(conn.execute("SELECT record_book, email FROM students").fetchall())


def check_indices():
    response = es.search(index="cdc.public.*", size=0, aggs={"tables": {"terms": {"field": "_index", "size": len(counts) + 1}}})
    buckets = response["aggregations"]["tables"]["buckets"]
    actual = {t["key"]: t["doc_count"] for t in buckets}
    return actual == counts


def check_cache():
    values = rds.mget([CDC_REDIS_PREFIX + rb for rb in students])
    for (rb, email), value in zip(students.items(), values):
        card = json.loads(value) if value else {}
        if card.get("record_book") != rb or card.get("email") != email or card.get("__deleted") == "true":
            return False
    return True


assert len(counts) == 11 and wait_until(check_indices, 60)[0], "Количество документов в индексах не совпало с PostgreSQL"
for index, count in counts.items():
    print(f"{index:<36} PostgreSQL = Elasticsearch = {count}")
assert students and wait_until(check_cache, 60)[0], "Карточки Redis расходятся с PostgreSQL"
print(f"Redis. Совпали номера зачёток и адреса всех студентов ({len(students)}).")
