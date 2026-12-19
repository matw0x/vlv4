"""
ЛР № 2. Необходимый объём аудитории для лекций курсов заданного семестра и года обучения,
в описании которых есть требования к техническим средствам.

  Шаг 1. Neo4j      — лекции курсов семестра с требованиями к техническим средствам (свойство tech_requirements узла
                      Lesson) и число их слушателей по расписанию: (студент)-[:MEMBER_OF]->(группа)-[:SCHEDULED]->(лекция);
                      поток определяют лекция, дата и аудитория (время в схеме не хранится);
  Шаг 2. PostgreSQL — полное описание найденных лекций (номер, тема, содержание) из источника истины;
  Шаг 3. MongoDB    — полная информация о курсах (документ курса с кафедрой, институтом, университетом).
"""
from collections import defaultdict

from fastapi import FastAPI, Query
from neo4j import GraphDatabase
from pymongo import MongoClient

from common import LECTURE, MONGO_DB, MONGO_URL, NEO4J_AUTH, NEO4J_URL, NO_EQUIPMENT, Trace, pg_pool, term_name

neo4j = GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH)
pg = pg_pool()
mongo = MongoClient(MONGO_URL)[MONGO_DB]
app = FastAPI(title="ЛР № 2")

LISTENERS_CYPHER = """
MATCH (c:Course {study_year: $study_year, semester: $semester})<-[:PART_OF]-(l:Lesson {kind: $lecture})
WITH c, l, toLower(trim(l.tech_requirements)) AS requirements
WHERE requirements <> '' AND NOT requirements CONTAINS $no_equipment AND requirements CONTAINS $equipment
MATCH (l)<-[s:SCHEDULED]-(g:Group)
WITH DISTINCT c, l, s.term AS term, toString(s.date) AS day, s.room AS room, g
RETURN c.code AS course_code, l.id AS lesson_id, l.tech_requirements AS tech_requirements,
       term, day, room, collect(g.code) AS groups, sum(COUNT { (g)<-[:MEMBER_OF]-() }) AS listeners
ORDER BY course_code, lesson_id, day, room
"""

LECTURES_SQL = """
SELECT id AS lesson_id, lesson_type, number, topic, content
FROM lessons
WHERE id = ANY(%(lesson_ids)s)
ORDER BY course_id, number
"""


@app.get("/report")
def report(study_year: int = Query(ge=1, le=6, description="Год обучения (курс)"),
           semester: int = Query(ge=1, le=2, description="Семестр года обучения: 1 — осенний, 2 — весенний"),
           equipment: str = Query("", max_length=100, description="Нужное оборудование, например «проектор» (необязательно)")):
    course_semester = (study_year - 1) * 2 + semester        # номер семестра от начала обучения (courses.semester)
    answer = {"study_year": study_year, "semester": semester, "course_semester": course_semester,
              "equipment": equipment, "courses": [], "trace": Trace()}
    trace = answer["trace"]

    # Шаг 1. Neo4j: лекции с требованиями к ТСО и число слушателей на каждом занятии
    trace.start()
    params = {"study_year": study_year, "semester": course_semester, "lecture": LECTURE,
              "no_equipment": NO_EQUIPMENT, "equipment": equipment.strip().lower()}
    streams = [r.data() for r in neo4j.execute_query(LISTENERS_CYPHER, params).records]
    trace.add("Neo4j", {"cypher": LISTENERS_CYPHER.strip(), "params": params}, streams)
    if not streams:
        return answer | {"message": "Нет проведённых лекций с такими требованиями к техническим средствам"}

    # Шаг 2. PostgreSQL: полное описание найденных лекций
    trace.start()
    sql_params = {"lesson_ids": sorted({s["lesson_id"] for s in streams})}
    with pg.connection() as conn:
        lectures = conn.execute(LECTURES_SQL, sql_params).fetchall()
    trace.add("PostgreSQL", {"sql": LECTURES_SQL.strip(), "params": sql_params}, lectures)

    # Шаг 3. MongoDB: полная информация о курсах
    trace.start()
    codes = sorted({s["course_code"] for s in streams})
    query = {"_id": {"$in": codes}}
    courses = {doc["_id"]: doc for doc in mongo.courses.find(query, {"lessons": 0})}
    trace.add("MongoDB", {"collection": "courses", "filter": query, "projection": {"lessons": 0}}, list(courses.values()))

    # В одной группе студент состоит ровно один раз (students.group_id). Считаем размер групп
    # по входящим связям, не разворачивая каждого студента на каждую лекцию.
    by_lesson = defaultdict(list)
    for stream in streams:
        by_lesson[stream["lesson_id"]].append(stream)
    by_course = defaultdict(list)
    for lec in lectures:
        sessions = by_lesson[lec["lesson_id"]]
        first = sessions[0]
        by_course[first["course_code"]].append(lec | {
            "tech_requirements": first["tech_requirements"],
            "streams": [{"term": s["term"], "term_name": term_name(s["term"]), "date": s["day"], "room": s["room"],
                         "groups": sorted(s["groups"]), "listeners": s["listeners"]} for s in sessions],
            "room_capacity": max(s["listeners"] for s in sessions),
        })
    for code in codes:
        answer["courses"].append({"course": courses[code], "lectures": by_course[code],
                                  "room_capacity": max(lec["room_capacity"] for lec in by_course[code])})
    return answer
