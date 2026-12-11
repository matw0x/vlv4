"""Константы и вспомогательные функции, общие для всех сервисов (бизнес-логики здесь нет)."""
import os
import re
import time
from datetime import date, timedelta

from fastapi import HTTPException
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# ---------- Адреса хранилищ (в контейнерах — имена служб Docker, на хосте — localhost) ----------
PG_ADMIN_DSN = os.environ.get("PG_ADMIN_DSN", "postgresql://admin:admin123@localhost:5432/labdb")
PG_DSN = os.environ.get("PG_DSN", "postgresql://admin:admin123@localhost:5432/university")
ES_URL = os.environ.get("ES_URL", "http://localhost:9200")
NEO4J_URL = os.environ.get("NEO4J_URL", "bolt://localhost:7687")
NEO4J_AUTH = ("neo4j", "password123")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://admin:admin123@localhost:27017")
MONGO_DB = "university"
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

# ЛР № 4: отдельный PostgreSQL с CDC и Kafka Connect
PG_CDC_ADMIN_DSN = os.environ.get("PG_CDC_ADMIN_DSN", "postgresql://admin:admin123@localhost:5433/postgres")
PG_CDC_DSN = os.environ.get("PG_CDC_DSN", "postgresql://admin:admin123@localhost:5433/university")
KAFKA_CONNECT_URL = os.environ.get("KAFKA_CONNECT_URL", "http://localhost:8083")
CONNECTORS_DIR = os.environ.get("CONNECTORS_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lab4", "connectors"))
CDC_PREVIOUS_TERM = (2025, 2)              # «схема предыдущего семестра»: данные весеннего семестра 2025/2026
CDC_ES_INDEX = "cdc.public.students"       # индекс, который создаёт Elasticsearch Sink (= имя топика Debezium)
CDC_REDIS_PREFIX = "cdc-student-"          # ключи Redis, которые пишет Redis Sink Connector
CDC_TEST_STUDENT = "9999001"               # зачётка тестового студента для проверки create/update/delete
CDC_WAIT_SECONDS = 60

# ---------- Адреса сервисов ЛР (для API Gateway) ----------
LAB_URLS = {n: os.environ.get(f"LAB{n}_URL", f"http://lab{n}:8000") for n in (1, 2, 3, 4)}

# ---------- JWT ----------
JWT_SECRET = os.environ.get("JWT_SECRET", "")
JWT_TTL_MIN = 30
PBKDF2_ITERATIONS = 200_000

# ---------- Загрузчик ----------
# schema.sql из ПР № 3 лежит в корне проекта; в контейнер монтируется как /schema.sql
SCHEMA_FILE = os.environ.get("SCHEMA_FILE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "schema.sql"))
DATA_UNTIL = date(2026, 10, 31)            # занятия после этой даты ещё не проведены
STUDENTS_PER_GROUP = 30                    # 36 групп × 30 = 1080 студентов

# ---------- Предметная область ----------
ES_INDEX = "lessons"
LECTURE = "лекция"
HOURS_PER_LECTURE = 2                      # одна лекция = 2 академических часа (ЛР № 3)
NO_EQUIPMENT = "не требуются"              # так в описании помечены лекции без технических средств (ЛР № 2)
TERM_RE = re.compile(r"^\d{4}-[12]$")      # семестр: «2025-1» — осенний, «2025-2» — весенний 2025/2026 уч. года


# ---------- Семестры ----------
def check_term(term: str) -> tuple[int, int]:
    """Проверить формат «ГГГГ-N» и вернуть (год, N); при ошибке — HTTP 422."""
    if not TERM_RE.match(term):
        raise HTTPException(422, f"Неверный семестр «{term}», ожидается ГГГГ-1 или ГГГГ-2")
    year, half = term.split("-")
    return int(year), int(half)


def terms_between(first: str, last: str) -> list[str]:
    """Все семестры с first по last включительно: 2025-1, 2026-1 -> [2025-1, 2025-2, 2026-1]."""
    (y, n), end = check_term(first), check_term(last)
    if (y, n) > end:
        raise HTTPException(422, "Начало периода позже его конца")
    terms = []
    while (y, n) <= end:
        terms.append(f"{y}-{n}")
        y, n = (y, 2) if n == 1 else (y + 1, 1)
    return terms


def term_of(day: date) -> str:
    """Семестр, к которому относится дата: сентябрь–январь — осенний, февраль–август — весенний."""
    if day.month >= 9:
        return f"{day.year}-1"
    return f"{day.year - 1}-1" if day.month == 1 else f"{day.year - 1}-2"


def first_monday(year: int, half: int) -> date:
    """Первый понедельник семестра: с 1 сентября (осенний) или с 9 февраля (весенний)."""
    start = date(year, 9, 1) if half == 1 else date(year + 1, 2, 9)
    return start + timedelta(days=-start.weekday() % 7)


def term_name(term: str) -> str:
    year, half = term.split("-")
    return f"{'осенний' if half == '1' else 'весенний'} семестр {year}/{int(year) + 1} уч. года"


# ---------- Трасса выполнения (вывод результата каждого шага в ответе API) ----------
class Trace(list):
    """Список шагов выборки: какое хранилище, какой запрос, сколько миллисекунд, что вернулось."""

    def start(self):
        self._started = time.perf_counter()

    def add(self, store, request, result):
        ms = round((time.perf_counter() - self._started) * 1000, 1)
        self.append({"step": len(self) + 1, "store": store, "request": request, "ms": ms, "result": result})


def pg_pool(dsn=PG_DSN):
    """Пул соединений PostgreSQL: строки — словари; перед выдачей соединение проверяется
    (если БД перезапускали, оборванное соединение заменяется новым)."""
    return ConnectionPool(dsn, kwargs={"row_factory": dict_row}, check=ConnectionPool.check_connection, open=True)


def log(message):
    print(message, flush=True)


def wait_until(check, timeout):
    """Опрашивать check() раз в 0,5 с, пока не вернёт истину; вернуть (результат, прошло секунд)."""
    started = time.perf_counter()
    while True:
        result = check()
        elapsed = round(time.perf_counter() - started, 1)
        if result or elapsed > timeout:
            return result, elapsed
        time.sleep(0.5)
