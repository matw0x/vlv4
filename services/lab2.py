"""
ЛР № 2. Необходимый объём аудитории для лекций курсов заданного семестра и года обучения,
в описании которых есть требования к техническим средствам.

  Шаг 1. Neo4j      — лекции курсов семестра с требованиями к техническим средствам (свойство tech_requirements узла
                      Lesson) и число их слушателей по расписанию: (студент)-[:MEMBER_OF]->(группа)-[:SCHEDULED]->(лекция);
                      слушатели считаются по каждому учебному семестру (весь поток групп);
  Шаг 2. PostgreSQL — полное описание найденных лекций (номер, тема, содержание) из источника истины;
  Шаг 3. MongoDB    — полная информация о курсах (документ курса с кафедрой, институтом, университетом).
"""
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
WHERE NOT toLower(l.tech_requirements) CONTAINS $no_equipment   // в описании есть требования к техническим средствам
  AND toLower(l.tech_requirements) CONTAINS $equipment          // и нужное оборудование (пустая строка — любое)
MATCH (l)<-[s:SCHEDULED]-(g:Group)<-[:MEMBER_OF]-(st:Student)  // кто слушал лекцию по расписанию
RETURN c.code AS course_code, l.id AS lesson_id, l.tech_requirements AS tech_requirements, s.term AS term,
       collect(DISTINCT g.code) AS groups, count(DISTINCT st) AS listeners
ORDER BY course_code, lesson_id, term
"""

LECTURES_SQL = """
SELECT id AS lesson_id, number, topic, content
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

    # Шаг 1. Neo4j: лекции с требованиями к ТСО и число слушателей в каждом учебном семестре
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

    # Сборка отчёта: курс -> лекции -> слушатели по семестрам; объём аудитории = максимум слушателей
    for code in codes:
        course_lectures = []
        for lec in lectures:
            lec_streams = [s for s in streams if s["lesson_id"] == lec["lesson_id"] and s["course_code"] == code]
            if not lec_streams:
                continue
            course_lectures.append(lec | {
                "tech_requirements": lec_streams[0]["tech_requirements"],
                "streams": [{"term": s["term"], "term_name": term_name(s["term"]), "groups": s["groups"],
                             "listeners": s["listeners"]} for s in lec_streams],
                "room_capacity": max(s["listeners"] for s in lec_streams),
            })
        answer["courses"].append({"course": courses[code], "lectures": course_lectures,
                                  "room_capacity": max(lec["room_capacity"] for lec in course_lectures)})
    return answer
