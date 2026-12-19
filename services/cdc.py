"""Общий сценарий проверки ЛР № 4 и № 5. Изменения выполняются только на стороне PostgreSQL."""
from uuid import uuid4

import httpx
import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row

from common import CDC_WAIT_SECONDS, KAFKA_CONNECT_URL, PG_CDC_DSN, Trace, wait_until

CREATE = """INSERT INTO students (record_book, group_id, last_name, first_name, middle_name, birth_date, email)
VALUES (%(rb)s, %(group)s, 'Тестов', 'Пётр', 'Иванович', '2005-05-05', %(email)s) RETURNING *"""
UPDATE = "UPDATE students SET email = %(email)s, group_id = %(group)s WHERE record_book = %(rb)s RETURNING *"
DELETE = "DELETE FROM students WHERE record_book = %(rb)s RETURNING *"


def status():
    response = httpx.get(f"{KAFKA_CONNECT_URL}/connectors", params={"expand": "status"}, timeout=10)
    connectors = response.raise_for_status().json()
    return {name: {"connector": c["status"]["connector"]["state"], "tasks": [t["state"] for t in c["status"]["tasks"]],
                   "type": c["status"]["type"]}
            for name, c in connectors.items()}


def run_check(probe, *, transfer=False):
    # Отдельная зачётка для каждого вызова. Старые события и параллельные проверки не влияют на результат.
    rb = "T" + uuid4().hex[:9]
    trace = Trace()
    with psycopg.connect(PG_CDC_DSN, autocommit=True, row_factory=dict_row) as conn:
        groups = conn.execute("SELECT id, code FROM study_groups ORDER BY id LIMIT 2").fetchall()
        if len(groups) < 2:
            raise HTTPException(503, "Для проверки нужны две учебные группы")
        operations = [
            ("Create", CREATE, {"rb": rb, "group": groups[0]["id"], "email": f"{rb}@study.ru"}),
            ("Update", UPDATE, {"rb": rb, "group": groups[1 if transfer else 0]["id"], "email": f"{rb}-new@study.ru"}),
            ("Delete", DELETE, {"rb": rb}),
        ]
        created = False
        try:
            for operation, sql, params in operations:
                trace.start()
                row = conn.execute(sql, params).fetchone()
                if not row:
                    raise HTTPException(409, "Проверочная запись не найдена")
                created = operation != "Delete"
                expected = row if created else None
                result = {}

                def delivered():
                    result.update(probe(rb, groups, expected))
                    return all(item["delivered"] for item in result.values())

                ok, seconds = wait_until(delivered, CDC_WAIT_SECONDS)
                trace.add(operation, {"sql": sql, "params": params, "postgresql_row": expected},
                          {"seconds": seconds, **result})
                if not ok:
                    break
        finally:
            if created:
                conn.execute(DELETE, {"rb": rb})
    return {"student": rb, "all_delivered": ok and len(trace) == 3, "trace": trace}
