"""
Загрузчик данных для ЛР № 1–3. Структура хранения — из ПР № 3 (schema.sql в корне проекта, не изменяется).

1. Создаёт БД university по schema.sql и наполняет её тестовыми данными: PostgreSQL — источник истины.
2. Строит из PostgreSQL представления в остальных хранилищах:
   Elasticsearch — индекс lessons: тексты занятий для полнотекстового поиска;
   Neo4j        — граф: университет ← институт ← кафедра ← группа ← студент, курс → кафедра, занятие → курс;
                  проведённое занятие — связь (группа)-[:SCHEDULED {schedule_id, date, term, room}]->(занятие);
   MongoDB      — документы groups (группа со студентами) и courses (курс с программой занятий);
   Redis        — карточки студентов student:{номер зачётки}.
"""
import random
from datetime import date, timedelta

import psycopg
import redis
from elasticsearch import Elasticsearch, helpers
from neo4j import GraphDatabase
from psycopg.rows import dict_row
from pymongo import MongoClient

import catalog as C
from common import (ES_INDEX, ES_URL, MONGO_DB, MONGO_URL, NEO4J_AUTH, NEO4J_URL, PG_ADMIN_DSN, PG_DSN, REDIS_URL,
                    SCHEMA_FILE, DATA_UNTIL, STUDENTS_PER_GROUP, first_monday, log, term_of)

TERMS = [(2025, 1), (2025, 2), (2026, 1)]   # семестры с данными: (учебный год, 1 — осень / 2 — весна)

# Полная карточка студента — для Redis и для документов групп в MongoDB
STUDENT_SQL = """
SELECT st.record_book, concat_ws(' ', st.last_name, st.first_name, st.middle_name) AS full_name,
       st.last_name, st.first_name, coalesce(st.middle_name, '') AS middle_name, st.birth_date::text AS birth_date,
       coalesce(st.email, '') AS email, g.code AS group_code, g.admission_year,
       sp.code AS specialty_code, sp.name AS specialty_name, d.code AS department_code, d.name AS department_name,
       i.name AS institute, u.name AS university, u.city
FROM students st
JOIN study_groups g ON g.id = st.group_id
JOIN specialties sp ON sp.id = g.specialty_id
JOIN departments d  ON d.id = g.department_id
JOIN institutes i   ON i.id = d.institute_id
JOIN universities u ON u.id = i.university_id
ORDER BY st.record_book
"""


# ================================================================ PostgreSQL
def create_database(admin_dsn=PG_ADMIN_DSN, dsn=PG_DSN):
    """Пересоздать БД university и применить к ней schema.sql из ПР № 3."""
    with psycopg.connect(admin_dsn, autocommit=True) as conn:      # CREATE DATABASE нельзя выполнять в транзакции
        conn.execute("DROP DATABASE IF EXISTS university WITH (FORCE)")
        conn.execute("CREATE DATABASE university")
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(open(SCHEMA_FILE, encoding="utf-8").read())
    log("PostgreSQL: БД university создана по schema.sql (ПР № 3)")


def fill_postgres(conn, terms=TERMS):
    rnd = random.Random(42)      # фиксированное зерно: при каждом запуске одинаковые данные
    cur = conn.cursor()

    def insert(sql, *values):    # INSERT ... RETURNING id -> id новой строки
        return cur.execute(sql + " RETURNING id", values).fetchone()["id"]

    # оргструктура
    uni = {short: insert("INSERT INTO universities (name, short_name, city) VALUES (%s, %s, %s)", name, short, city)
           for short, name, city in C.UNIVERSITIES}
    inst = {short: insert("INSERT INTO institutes (university_id, name, short_name) VALUES (%s, %s, %s)", uni[u], name, short)
            for u, short, name in C.INSTITUTES}
    dep = {code: insert("INSERT INTO departments (institute_id, code, name) VALUES (%s, %s, %s)", inst[i], code, name)
           for i, code, name in C.DEPARTMENTS}
    spec = {code: insert("INSERT INTO specialties (code, name) VALUES (%s, %s)", code, name) for code, name in C.SPECIALTIES}
    for d, s, graduating in C.DEPARTMENT_SPECIALTIES:
        cur.execute("INSERT INTO department_specialties VALUES (%s, %s, %s)", (dep[d], spec[s], graduating))

    # группы и студенты
    groups = {}   # шифр группы -> {id, кафедра, год набора, студенты: [(зачётка, склонность к посещению)]}
    for group_no, (code, d, s, year) in enumerate(C.GROUPS, start=1):
        group_id = insert("INSERT INTO study_groups (department_id, specialty_id, code, admission_year) VALUES (%s, %s, %s, %s)",
                          dep[d], spec[s], code, year)
        groups[code] = {"id": group_id, "department": d, "year": year, "students": []}
        for n in range(1, STUDENTS_PER_GROUP + 1):
            female = rnd.random() < 0.4
            last = rnd.choice(C.LAST_NAMES_M) + ("а" if female else "")
            first = rnd.choice(C.FIRST_NAMES_F if female else C.FIRST_NAMES_M)
            middle = C.PATRONYMIC[rnd.choice(C.FATHER_NAMES)][1 if female else 0]
            record_book = f"{year % 100}{group_no:02d}{n:03d}"            # 23 01 001: год набора, группа, номер
            birth = date(year - 18, 1, 1) + timedelta(days=rnd.randint(0, 600))
            cur.execute("INSERT INTO students VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (record_book, group_id, last, first, middle, birth, f"s{record_book}@study.ru"))
            # склонность к посещению: у ~15 % студентов около 50 %, у остальных около 80 %
            p = rnd.betavariate(4, 4) if rnd.random() < 0.15 else rnd.betavariate(9, 2)
            groups[code]["students"].append((record_book, p))

    # курсы и программа занятий
    courses = {}  # код курса -> {id, кафедра, семестр, занятия: [(id, вид, номер)]}
    for d, code, name, semester, special, lectures, practices in C.COURSES:
        course_id = insert("INSERT INTO courses (department_id, code, name, description, semester, is_special_discipline) "
                           "VALUES (%s, %s, %s, %s, %s, %s)",
                           dep[d], code, name, f"Дисциплина «{name}» изучает темы: {', '.join(lectures)}.", semester, special)
        lessons = []
        for number, topic in enumerate(lectures, start=1):
            a, b = rnd.sample([t for t in lectures if t != topic], 2)
            content = (f"Лекция посвящена теме «{topic}» в рамках дисциплины «{name}». "
                       f"Рассматриваются основные понятия, назначение и типовые сценарии применения. "
                       f"Показана связь с темами «{a}» и «{b}». Разбираются практические примеры и типичные ошибки.")
            lesson_id = insert("INSERT INTO lessons (course_id, lesson_type, number, topic, content, tech_requirements) "
                               "VALUES (%s, 'лекция', %s, %s, %s, %s)",
                               course_id, number, topic[0].upper() + topic[1:], content, rnd.choice(C.TECH_REQUIREMENTS_LECTURE))
            lessons.append((lesson_id, "лекция", number))
        for number, topic in enumerate(practices, start=1):
            lesson_id = insert("INSERT INTO lessons (course_id, lesson_type, number, topic, content, tech_requirements) "
                               "VALUES (%s, 'практика', %s, %s, %s, %s)",
                               course_id, number, topic, f"Практическое занятие «{topic}» по дисциплине «{name}».",
                               rnd.choice(C.TECH_REQUIREMENTS_PRACTICE))
            lessons.append((lesson_id, "практика", number))
        courses[code] = {"id": course_id, "department": d, "semester": semester, "lessons": lessons}

    # учебный план группы: курсы своей кафедры + курсы других кафедр (EXTRA_COURSES)
    plan = {g: [c for c in courses if courses[c]["department"] == groups[g]["department"]] for g in groups}
    for g, c in C.EXTRA_COURSES:
        plan[g].append(c)

    # расписание и отметки посещения (у каждой группы по каждому занятию отметка для каждого студента)
    marks, sessions = [], 0
    for year, half in terms:
        start = first_monday(year, half)
        for g, info in groups.items():
            semester = (year - info["year"]) * 2 + half                     # какой семестр идёт у группы
            term_courses = [c for c in plan[g] if courses[c]["semester"] == semester]
            for day, c in enumerate(term_courses):                           # у каждого курса свой день недели
                for lesson_id, kind, number in courses[c]["lessons"]:
                    week = 2 * (number - 1) if kind == "лекция" else 4 * number - 1   # лекции раз в 2 недели, практики раз в 4
                    when = start + timedelta(weeks=week, days=day)
                    if when > DATA_UNTIL:
                        continue
                    room = f"Л-{101 + day}" if kind == "лекция" else f"К-{201 + day}"
                    schedule_id = insert("INSERT INTO schedule (group_id, lesson_id, session_date, room) VALUES (%s, %s, %s, %s)",
                                         info["id"], lesson_id, when, room)
                    sessions += 1
                    for record_book, p in info["students"]:
                        marks.append((schedule_id, record_book, term_of(when), rnd.random() < p))

    with cur.copy("COPY attendance (schedule_id, record_book, term, attended) FROM STDIN") as copy:   # массовая загрузка
        for row in marks:
            copy.write_row(row)
    conn.commit()
    log(f"PostgreSQL: {len(groups)} групп, {len(groups) * STUDENTS_PER_GROUP} студентов, {len(courses)} курсов, "
        f"{sum(len(c['lessons']) for c in courses.values())} занятий программы, {sessions} занятий в расписании, "
        f"{len(marks)} отметок посещения")


# ================================================================ Elasticsearch
def to_elasticsearch(conn):
    es = Elasticsearch(ES_URL)
    es.options(ignore_status=404).indices.delete(index=ES_INDEX)
    es.indices.create(index=ES_INDEX, settings={"number_of_shards": 1, "number_of_replicas": 0}, mappings={"properties": {
        "lesson_id": {"type": "integer"},
        "lesson_type": {"type": "keyword"},              # keyword — точное значение для фильтра
        "course_code": {"type": "keyword"},
        "course_name": {"type": "text", "analyzer": "russian"},
        "department_code": {"type": "keyword"},
        "semester": {"type": "integer"},
        "is_special_discipline": {"type": "boolean"},
        "topic": {"type": "text", "analyzer": "russian"},     # text + russian — поиск с учётом словоформ
        "content": {"type": "text", "analyzer": "russian"},
        "tech_requirements": {"type": "text", "analyzer": "russian"},
    }})
    rows = conn.execute("""
        SELECT l.id AS lesson_id, l.lesson_type, c.code AS course_code, c.name AS course_name, d.code AS department_code,
               c.semester, c.is_special_discipline, l.topic, l.content, l.tech_requirements
        FROM lessons l JOIN courses c ON c.id = l.course_id JOIN departments d ON d.id = c.department_id
    """).fetchall()
    helpers.bulk(es, ({"_index": ES_INDEX, "_id": r["lesson_id"], "_source": r} for r in rows), refresh="wait_for")
    log(f"Elasticsearch: индекс {ES_INDEX}, документов {len(rows)}")


# ================================================================ Neo4j
def to_neo4j(conn):
    def rows(sql):
        return conn.execute(sql).fetchall()

    with GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH) as driver:
        def run(cypher, data=None):
            driver.execute_query(cypher, rows=data)

        run("MATCH (n:University|Institute|Department|Specialty|Group|Student|Course|Lesson) DETACH DELETE n")
        for label, key in [("University", "short_name"), ("Department", "code"), ("Specialty", "code"), ("Group", "code"),
                           ("Student", "record_book"), ("Course", "code"), ("Lesson", "id")]:
            run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS UNIQUE")   # уникальность + индекс

        run("CREATE INDEX course_period IF NOT EXISTS FOR (c:Course) ON (c.study_year, c.semester)")
        run("""UNWIND $rows AS r
               MERGE (u:University {short_name: r.uni_short}) SET u.name = r.university, u.city = r.city
               MERGE (i:Institute {name: r.institute})-[:PART_OF]->(u)
               CREATE (:Department {code: r.code, name: r.name})-[:PART_OF]->(i)""",
            rows("""SELECT d.code, d.name, i.name AS institute, u.short_name AS uni_short, u.name AS university, u.city
                    FROM departments d JOIN institutes i ON i.id = d.institute_id JOIN universities u ON u.id = i.university_id"""))
        run("UNWIND $rows AS r CREATE (:Specialty {code: r.code, name: r.name})", rows("SELECT code, name FROM specialties"))
        run("""UNWIND $rows AS r
               MATCH (d:Department {code: r.department}), (s:Specialty {code: r.specialty})
               CREATE (d)<-[:BELONGS_TO]-(:Group {code: r.code, admission_year: r.admission_year})-[:STUDIES]->(s)""",
            rows("""SELECT g.code, g.admission_year, d.code AS department, s.code AS specialty
                    FROM study_groups g JOIN departments d ON d.id = g.department_id JOIN specialties s ON s.id = g.specialty_id"""))
        run("""UNWIND $rows AS r
               MATCH (g:Group {code: r.group_code})
               CREATE (:Student {record_book: r.record_book, name: r.full_name})-[:MEMBER_OF]->(g)""",
            rows(STUDENT_SQL))
        run("""UNWIND $rows AS r
               MATCH (d:Department {code: r.department})
               CREATE (:Course {code: r.code, name: r.name, semester: r.semester, study_year: r.study_year,
                                special: r.is_special_discipline})-[:BELONGS_TO]->(d)""",
            rows("""SELECT c.code, c.name, c.semester, c.study_year, c.is_special_discipline, d.code AS department
                    FROM courses c JOIN departments d ON d.id = c.department_id"""))
        run("""UNWIND $rows AS r
               MATCH (c:Course {code: r.course})
               CREATE (:Lesson {id: r.id, kind: r.lesson_type, number: r.number, topic: r.topic,
                                tech_requirements: r.tech_requirements})-[:PART_OF]->(c)""",
            rows("SELECT l.id, l.lesson_type, l.number, l.topic, l.tech_requirements, c.code AS course "
                 "FROM lessons l JOIN courses c ON c.id = l.course_id"))
        schedule = rows("SELECT s.id, s.lesson_id, s.session_date, s.room, g.code AS group_code "
                        "FROM schedule s JOIN study_groups g ON g.id = s.group_id")
        for r in schedule:
            r["term"] = term_of(r["session_date"])
        run("""UNWIND $rows AS r
               MATCH (g:Group {code: r.group_code}), (l:Lesson {id: r.lesson_id})
               CREATE (g)-[:SCHEDULED {schedule_id: r.id, date: r.session_date, term: r.term, room: r.room}]->(l)""",
            schedule)

        stats = driver.execute_query("MATCH (n:University|Institute|Department|Specialty|Group|Student|Course|Lesson) "
                                     "RETURN count(n) AS nodes, sum(COUNT { (n)-->() }) AS rels").records[0]
    log(f"Neo4j: узлов {stats['nodes']}, связей {stats['rels']}")


# ================================================================ MongoDB
def to_mongo(conn):
    db = MongoClient(MONGO_URL)[MONGO_DB]
    db.groups.drop()
    db.courses.drop()

    groups = {}
    for s in conn.execute(STUDENT_SQL).fetchall():
        group = groups.setdefault(s["group_code"], {
            "_id": s["group_code"], "admission_year": s["admission_year"],
            "specialty": {"code": s["specialty_code"], "name": s["specialty_name"]},
            "department": {"code": s["department_code"], "name": s["department_name"]},
            "institute": s["institute"], "university": s["university"], "city": s["city"], "students": [],
        })
        group["students"].append({k: s[k] for k in ("record_book", "full_name", "last_name", "first_name",
                                                    "middle_name", "birth_date", "email")})
    db.groups.insert_many(list(groups.values()))

    courses = {}
    for r in conn.execute("""
            SELECT c.code, c.name, c.description, c.semester, c.study_year, c.is_special_discipline,
                   d.code AS department_code, d.name AS department_name, i.name AS institute, u.name AS university,
                   l.lesson_type, l.number, l.topic, l.tech_requirements
            FROM courses c
            JOIN departments d  ON d.id = c.department_id
            JOIN institutes i   ON i.id = d.institute_id
            JOIN universities u ON u.id = i.university_id
            JOIN lessons l      ON l.course_id = c.id
            ORDER BY c.code, l.lesson_type, l.number""").fetchall():
        course = courses.setdefault(r["code"], {
            "_id": r["code"], "name": r["name"], "description": r["description"], "semester": r["semester"],
            "study_year": r["study_year"], "is_special_discipline": r["is_special_discipline"],
            "department": {"code": r["department_code"], "name": r["department_name"]},
            "institute": r["institute"], "university": r["university"], "lessons": [],
        })
        course["lessons"].append({k: r[k] for k in ("lesson_type", "number", "topic", "tech_requirements")})
    db.courses.insert_many(list(courses.values()))
    log(f"MongoDB: документов groups {len(groups)}, courses {len(courses)}")


# ================================================================ Redis
def to_redis(conn):
    r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    old_keys = list(r.scan_iter("student:*"))
    if old_keys:
        r.delete(*old_keys)
    cards = conn.execute(STUDENT_SQL).fetchall()
    pipe = r.pipeline()                     # все команды уходят одним пакетом
    for card in cards:
        pipe.hset(f"student:{card['record_book']}", mapping=card)
    pipe.execute()
    log(f"Redis: карточек студентов {len(cards)}")


def main():
    create_database()
    with psycopg.connect(PG_DSN, row_factory=dict_row) as conn:
        fill_postgres(conn)
        to_elasticsearch(conn)
        to_neo4j(conn)
        to_mongo(conn)
        to_redis(conn)
    log("Загрузка завершена")


if __name__ == "__main__":
    main()
