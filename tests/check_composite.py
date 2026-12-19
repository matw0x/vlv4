"""Проверка составного ключа в Elasticsearch. Изменяем только временную связь кафедры."""
import json

import psycopg
from elasticsearch import Elasticsearch

from common import ES_URL, PG_CDC_DSN, wait_until

es = Elasticsearch(ES_URL)
index = "cdc.public.department_specialties"


def check(expected):
    def matches():
        doc = es.options(ignore_status=404).get(index=index, id=key)
        if expected is None:
            return doc.get("found") is False
        return doc.get("_source", {}).get("is_graduating") is expected

    ok, seconds = wait_until(matches, 30)
    print(f"_id={key}, is_graduating={expected}, доставлено={ok}, {seconds} с")
    assert ok


with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
    pair = conn.execute("""
        INSERT INTO department_specialties (department_id, specialty_id, is_graduating)
        SELECT d.id, s.id, true FROM departments d CROSS JOIN specialties s
        WHERE NOT EXISTS (SELECT FROM department_specialties WHERE department_id=d.id AND specialty_id=s.id)
        ORDER BY d.id, s.id LIMIT 1 RETURNING department_id, specialty_id
    """).fetchone()
    assert pair, "Нет свободной пары кафедры и специальности"
    key = json.dumps(dict(zip(("department_id", "specialty_id"), pair)), separators=(",", ":"))
    where = " WHERE department_id=%s AND specialty_id=%s"
    try:
        check(True)
        conn.execute("UPDATE department_specialties SET is_graduating=false" + where, pair)
        check(False)
    finally:
        conn.execute("DELETE FROM department_specialties" + where, pair)
    check(None)
