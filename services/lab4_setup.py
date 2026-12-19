"""Подготовка стенда CDC. Повторный запуск сохраняет БД и смещения Kafka."""
import argparse
import json
from pathlib import Path

import httpx
import psycopg
from neo4j import GraphDatabase
from psycopg.rows import dict_row

import loader
from common import (CDC_PREVIOUS_TERM, CONNECTORS_DIR, KAFKA_CONNECT_URL, NEO4J_AUTH, NEO4J_URL,
                    PG_CDC_ADMIN_DSN, PG_CDC_DSN, SCHEMA_FILE, log, wait_until)


def prepare_database():
    with psycopg.connect(PG_CDC_ADMIN_DSN, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'university'").fetchone():
            conn.execute("CREATE DATABASE university")
    with psycopg.connect(PG_CDC_DSN, autocommit=True, row_factory=dict_row) as conn:
        if not conn.execute("SELECT to_regclass('public.universities') AS tbl").fetchone()["tbl"]:
            conn.execute(Path(SCHEMA_FILE).read_text(encoding="utf-8"))
        if not conn.execute("SELECT 1 FROM universities LIMIT 1").fetchone():
            conn.autocommit = False
            loader.fill_postgres(conn, [CDC_PREVIOUS_TERM])
            conn.autocommit = True
        # Номер прежней группы нужен обработчику MongoDB при переводе и удалении студента.
        conn.execute("ALTER TABLE students REPLICA IDENTITY FULL")
        if not conn.execute("SELECT 1 FROM pg_publication WHERE pubname = 'pub'").fetchone():
            conn.execute("CREATE PUBLICATION pub FOR ALL TABLES WITH (publish_via_partition_root = true)")
        publication = conn.execute("SELECT puballtables, pubviaroot FROM pg_publication WHERE pubname = 'pub'").fetchone()
        if not all(publication.values()):
            raise RuntimeError("Публикация pub должна включать все таблицы и publish_via_partition_root")
        count = conn.execute("SELECT count(*) FROM pg_publication_tables WHERE pubname = 'pub'").fetchone()["count"]
        log(f"Публикация pub, таблиц {count}. Для students включена REPLICA IDENTITY FULL")


def check_wal2json():
    with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
        log("Параметры CDC: " + ", ".join(f"{name}={conn.execute(f'SHOW {name}').fetchone()[0]}"
                                          for name in ("wal_level", "max_wal_senders", "max_replication_slots")))
        # Временный слот удаляется автоматически даже при ошибке проверки.
        conn.execute("SELECT pg_create_logical_replication_slot('wal2json_check', 'wal2json', true)")
        conn.execute("UPDATE universities SET city = city WHERE id = (SELECT min(id) FROM universities)")
        change = conn.execute("SELECT data FROM pg_logical_slot_get_changes('wal2json_check', NULL, NULL)").fetchone()[0]
    log(f"wal2json: модуль работает, изменение в формате JSON: {change[:300]}")


def prepare_graph():
    # Метки CDC отделены от аналитического графа загрузчика ЛР № 1–3.
    with GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH) as graph:
        for label in ("CdcDepartment", "CdcGroup", "CdcStudent", "CdcCourse", "CdcLesson"):
            key = "record_book" if label == "CdcStudent" else "id"
            graph.execute_query(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS UNIQUE")
        graph.execute_query("CREATE CONSTRAINT IF NOT EXISTS FOR ()-[s:CDC_SCHEDULED]-() REQUIRE s.id IS UNIQUE")
        graph.execute_query("CALL db.awaitIndexes()")


def register_connectors(*, lab4_only=False):
    with httpx.Client(base_url=KAFKA_CONNECT_URL, timeout=60) as client:
        for path in sorted(Path(CONNECTORS_DIR).glob("*.json")):
            connector = json.loads(path.read_text(encoding="utf-8"))
            name = connector["name"]
            if lab4_only and name not in {"postgres-source", "elasticsearch-sink", "redis-sink"}:
                continue
            url = f"/connectors/{name}"
            current = client.get(url + "/config")
            if current.status_code == 404 or current.raise_for_status().json() != dict(connector["config"], name=name):
                response = client.put(url + "/config", json=connector["config"])
                if response.is_error:
                    raise RuntimeError(f"{name}: {response.text}")
            restarted = False

            def running():
                nonlocal restarted
                response = client.get(url + "/status")
                if response.status_code == 404:
                    return False
                status = response.raise_for_status().json()
                workers = [status["connector"], *status["tasks"]]
                if not restarted and any(w["state"] == "FAILED" for w in workers):
                    client.post(url + "/restart", params={"includeTasks": "true", "onlyFailed": "true"}).raise_for_status()
                    restarted = True
                return status["tasks"] and all(w["state"] == "RUNNING" for w in workers)

            ok, seconds = wait_until(running, 90)
            if not ok:
                raise RuntimeError(f"{name}: {client.get(url + '/status').text}")
            log(f"Коннектор {name}: RUNNING ({seconds} с)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lab4-only", action="store_true", help="Отдельный стенд без приёмников ЛР № 5")
    args = parser.parse_args()
    prepare_database()
    check_wal2json()
    if not args.lab4_only:
        prepare_graph()
    register_connectors(lab4_only=args.lab4_only)
    log("Подготовка ЛР № 4 завершена" if args.lab4_only else "Подготовка ЛР № 4–5 завершена")
