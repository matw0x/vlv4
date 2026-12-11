"""
ЛР № 3. Отчёт по группе за период: для каждого студента и каждого курса — запланированные и прослушанные часы
лекций (1 лекция = 2 академических часа). Учитываются только лекции специальных дисциплин кафедры группы:
у курса есть признак спецдисциплины И курс принадлежит той же кафедре, что и группа (проверяется по связям графа).

  Шаг 1. Neo4j      — студенты группы и лекции спецдисциплин её кафедры, проведённые у группы за период:
                      (группа)-[:BELONGS_TO]->(кафедра)<-[:BELONGS_TO]-(курс)<-[:PART_OF]-(лекция)<-[:SCHEDULED]-(группа);
  Шаг 2. PostgreSQL — полная информация о курсах (courses) и посещения этих лекций (attendance, секции по семестрам);
  Шаг 3. Redis      — полная информация о студентах по номеру зачётной книжки;
  Шаг 4. MongoDB    — полная информация о группе: специальность, кафедра, институт, университет.
"""
from collections import Counter

import redis
from fastapi import FastAPI, HTTPException, Query
from neo4j import GraphDatabase
from pymongo import MongoClient

from common import (HOURS_PER_LECTURE, LECTURE, MONGO_DB, MONGO_URL, NEO4J_AUTH, NEO4J_URL, REDIS_URL, Trace, pg_pool,
                    term_name, terms_between)

neo4j = GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH)
pg = pg_pool()
rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
mongo = MongoClient(MONGO_URL)[MONGO_DB]
app = FastAPI(title="ЛР № 3")

GROUP_CYPHER = """
MATCH (g:Group {code: $group})-[:BELONGS_TO]->(d:Department)
MATCH (st:Student)-[:MEMBER_OF]->(g)
WITH g, d, collect(st.record_book) AS students
OPTIONAL MATCH (g)-[s:SCHEDULED]->(l:Lesson {kind: $lecture})-[:PART_OF]->(c:Course {special: true})-[:BELONGS_TO]->(d)
WHERE s.term IN $terms
WITH d, students, c, collect(s.schedule_id) AS sessions
RETURN d.code AS department, students,
       collect(CASE WHEN c IS NULL THEN null ELSE {course_code: c.code, sessions: sessions} END) AS courses
"""

COURSES_SQL = """
SELECT code AS course_code, name AS course_name, description, semester, study_year, is_special_discipline
FROM courses
WHERE code = ANY(%(codes)s)
ORDER BY semester, code
"""

VISITS_SQL = """
SELECT record_book, schedule_id
FROM attendance
WHERE term = ANY(%(terms)s)              -- ключ секционирования: только семестры периода
  AND schedule_id = ANY(%(sessions)s)    -- лекции спецдисциплин, проведённые у группы (из Neo4j)
  AND attended
"""


@app.get("/report")
def report(group: str = Query(min_length=2, max_length=20, description="Шифр группы, например ИБ-23"),
           from_term: str = Query(description="Начало периода, ГГГГ-N (N = 1 осенний, 2 весенний)"),
           to_term: str = Query(description="Конец периода, ГГГГ-N")):
    terms = terms_between(from_term, to_term)
    period = {"from_term": from_term, "to_term": to_term, "terms": terms,
              "description": f"{term_name(from_term)} — {term_name(to_term)}"}
    answer = {"group": None, "period": period, "hours_per_lecture": HOURS_PER_LECTURE,
              "courses": [], "students": [], "trace": Trace()}
    trace = answer["trace"]

    # Шаг 1. Neo4j: студенты группы и проведённые у неё лекции спецдисциплин её кафедры за период
    trace.start()
    rows = neo4j.execute_query(GROUP_CYPHER, group=group, lecture=LECTURE, terms=terms).records
    trace.add("Neo4j", GROUP_CYPHER.strip(), [r.data() for r in rows])
    if not rows:
        raise HTTPException(404, f"Группа «{group}» не найдена")
    students, courses = rows[0]["students"], rows[0]["courses"]
    course_of = {s: c["course_code"] for c in courses for s in c["sessions"]}   # занятие -> курс

    # Шаг 2. PostgreSQL: полная информация о курсах и посещения их лекций студентами
    trace.start()
    with pg.connection() as conn:
        course_rows = conn.execute(COURSES_SQL, {"codes": [c["course_code"] for c in courses]}).fetchall()
        params = {"terms": terms, "sessions": sorted(course_of)}
        visits = conn.execute(VISITS_SQL, params).fetchall()
    attended = Counter((v["record_book"], course_of[v["schedule_id"]]) for v in visits)   # (студент, курс) -> посещено
    trace.add("PostgreSQL", {"sql": COURSES_SQL.strip() + "\n\n" + VISITS_SQL.strip(), "params": params},
              {"courses": course_rows, "visits": len(visits)})

    # Шаг 3. Redis: карточки студентов
    trace.start()
    pipe = rds.pipeline()
    for rb in students:
        pipe.hgetall(f"student:{rb}")
    cards = dict(zip(students, pipe.execute()))
    trace.add("Redis", f"HGETALL student:<зачётка> × {len(students)} (pipeline)", cards)

    # Шаг 4. MongoDB: полная информация о группе (без списка студентов — он уже получен из Redis)
    trace.start()
    group_doc = mongo.groups.find_one({"_id": group}, {"students": 0})
    trace.add("MongoDB", {"collection": "groups", "filter": {"_id": group}, "projection": {"students": 0}}, group_doc)

    # Сборка отчёта: запланировано — лекции курса, проведённые у группы за период; прослушано — посещённые
    planned = {c["course_code"]: len(c["sessions"]) for c in courses}
    answer["group"] = group_doc
    answer["courses"] = [c | {"planned_hours": planned[c["course_code"]] * HOURS_PER_LECTURE} for c in course_rows]
    for rb in sorted(students):
        rows = [{"course_code": c["course_code"],
                 "planned_hours": planned[c["course_code"]] * HOURS_PER_LECTURE,
                 "attended_hours": attended[(rb, c["course_code"])] * HOURS_PER_LECTURE} for c in course_rows]
        answer["students"].append({"student": cards[rb], "courses": rows,
                                   "planned_hours": sum(r["planned_hours"] for r in rows),
                                   "attended_hours": sum(r["attended_hours"] for r in rows)})
    return answer
