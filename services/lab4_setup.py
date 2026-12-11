"""
ЛР № 4, подготовка стенда CDC (однократный запуск после старта pg-cdc и Kafka Connect):

  1. pg-cdc: схема ПР № 3 (schema.sql) и данные предыдущего семестра;
  2. проверка модуля wal2json: слот логической репликации с плагином wal2json, изменение строки, чтение изменения;
  3. публикация CREATE PUBLICATION pub FOR ALL TABLES — её читает Debezium (плагин pgoutput);
  4. регистрация коннекторов из lab4/connectors: Debezium PostgreSQL Source (с начальным снимком),
     Elasticsearch Sink (все топики), Redis Sink (топик таблицы students, которая кешируется в Redis).
"""
import glob
import json
import os

import httpx
import psycopg
from psycopg.rows import dict_row

import loader
from common import CDC_PREVIOUS_TERM, CONNECTORS_DIR, KAFKA_CONNECT_URL, PG_CDC_ADMIN_DSN, PG_CDC_DSN, log, wait_until


def prepare_database():
    loader.create_database(PG_CDC_ADMIN_DSN, PG_CDC_DSN)
    with psycopg.connect(PG_CDC_DSN, row_factory=dict_row) as conn:
        loader.fill_postgres(conn, [CDC_PREVIOUS_TERM])


def check_wal2json():
    with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
        log("Параметры CDC: " + ", ".join(f"{name}={conn.execute(f'SHOW {name}').fetchone()[0]}"
                                          for name in ("wal_level", "max_wal_senders", "max_replication_slots")))
        conn.execute("SELECT pg_create_logical_replication_slot('wal2json_check', 'wal2json')")
        conn.execute("UPDATE universities SET city = city WHERE id = 1")
        change = conn.execute("SELECT data FROM pg_logical_slot_get_changes('wal2json_check', NULL, NULL)").fetchone()[0]
        conn.execute("SELECT pg_drop_replication_slot('wal2json_check')")
    log(f"wal2json: модуль работает, изменение в формате JSON: {change[:300]}")


def create_publication():
    with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
        # publish_via_partition_root: изменения секций attendance_* публикуются как изменения самой attendance
        conn.execute("CREATE PUBLICATION pub FOR ALL TABLES WITH (publish_via_partition_root = true)")
        tables = conn.execute("SELECT count(*) FROM pg_publication_tables WHERE pubname = 'pub'").fetchone()[0]
    log(f"Публикация pub создана, таблиц: {tables}")


def register_connectors():
    for path in sorted(glob.glob(os.path.join(CONNECTORS_DIR, "*.json"))):
        connector = json.load(open(path, encoding="utf-8"))
        httpx.put(f"{KAFKA_CONNECT_URL}/connectors/{connector['name']}/config", json=connector["config"]).raise_for_status()
        state, seconds = wait_until(lambda: connector_state(connector["name"]) == "RUNNING", 60)
        log(f"Коннектор {connector['name']}: {'RUNNING' if state else connector_state(connector['name'])} ({seconds} с)")


def connector_state(name):
    """RUNNING, если работают и коннектор, и все его задачи; иначе состояние с причиной; None — не зарегистрирован."""
    response = httpx.get(f"{KAFKA_CONNECT_URL}/connectors/{name}/status")
    if response.status_code != 200:
        return None
    status = response.json()
    states = [status["connector"]["state"]] + [t["state"] for t in status["tasks"]]
    if states[1:] and all(s == "RUNNING" for s in states):
        return "RUNNING"
    errors = [t.get("trace", "")[:300] for t in status["tasks"] if t["state"] == "FAILED"]
    return f"{states} {errors}"


def main():
    if connector_state("postgres-source"):
        log("Стенд CDC уже настроен (коннекторы зарегистрированы) — пропускаем")
        return
    prepare_database()
    check_wal2json()
    create_publication()
    register_connectors()
    log("Подготовка ЛР № 4 завершена")


if __name__ == "__main__":
    main()
