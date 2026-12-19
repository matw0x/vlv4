"""Изменение данных родительской группы не должно стирать вложенные карточки."""
from uuid import uuid4

import psycopg

from common import PG_CDC_DSN, wait_until
from lab5 import db, graph


def check(code, student=False):
    def matches():
        doc = db.groups.find_one({"_id": gid})
        nodes = graph.execute_query("MATCH (g:CdcGroup {id: $id}) RETURN g.code AS code", id=gid).records
        if code is None:
            return not nodes and doc is None
        roster = (doc or {}).get("students", {})
        return (len(nodes) == 1 and nodes[0]["code"] == code and (doc or {}).get("group", {}).get("code") == code
                and (roster.get(rb, {}).get("record_book") == rb if student else not roster))

    ok, seconds = wait_until(matches, 30)
    print(f"Группа {gid}, шифр {code}, вложенный студент {student}, совпадение Neo4j и MongoDB {ok}, {seconds} с")
    assert ok


with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
    rb = "T" + uuid4().hex[:9]
    gid, = conn.execute("""INSERT INTO study_groups (department_id, specialty_id, code, admission_year)
                           SELECT department_id, specialty_id, %s, 2025 FROM department_specialties
                           ORDER BY department_id, specialty_id LIMIT 1 RETURNING id""", (rb,)).fetchone()
    try:
        check(rb)
        conn.execute("INSERT INTO students (record_book, group_id, last_name, first_name) VALUES (%s, %s, 'Тестов', 'Пётр')",
                     (rb, gid))
        check(rb, student=True)
        conn.execute("UPDATE study_groups SET code=%s WHERE id=%s", (rb + "-2", gid))
        check(rb + "-2", student=True)
    finally:
        try:
            conn.execute("DELETE FROM students WHERE record_book=%s AND group_id=%s", (rb, gid))
            check(rb + "-2")
        finally:
            conn.execute("DELETE FROM study_groups WHERE id=%s", (gid,))
    check(None)
