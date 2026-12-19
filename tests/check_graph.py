"""Сверка графа и двух представлений MongoDB с источником CDC."""
import psycopg

from common import PG_CDC_DSN, wait_until
from lab5 import db, graph

GRAPH = """
MATCH (s:CdcStudent)-[:MEMBER_OF]->(g:CdcGroup)
RETURN s.record_book AS rb, g.id AS gid
"""
SCHEDULE = """
MATCH (g:CdcGroup)-[s:CDC_SCHEDULED]->(l:CdcLesson)-[:PART_OF]->(c:CdcCourse)-[:BELONGS_TO]->(:CdcDepartment)
RETURN s.id AS sid, g.id AS gid, l.id AS lid, c.id AS cid
"""


def snapshot():
    links = [(r["rb"], r["gid"]) for r in graph.execute_query(GRAPH).records]
    sessions = [tuple(r.values()) for r in graph.execute_query(SCHEDULE).records]
    cards = [(d["_id"]["record_book"], d["group_id"]) for d in db.students.find({}, {"group_id": 1})]
    groups = list(db.groups.find())
    roster = [(s["record_book"], d["_id"]) for d in groups for s in d.get("students", {}).values()]
    return (len(groups) == group_count and all("group" in d for d in groups)
            and all(sorted(rows) == students for rows in (links, cards, roster))
            and sorted(sessions) == schedule)


with psycopg.connect(PG_CDC_DSN, autocommit=True) as conn:
    students = sorted(conn.execute("SELECT record_book, group_id FROM students").fetchall())
    group_count = conn.execute("SELECT count(*) FROM study_groups").fetchone()[0]
    schedule = sorted(conn.execute("SELECT s.id, s.group_id, l.id, l.course_id FROM schedule s "
                                   "JOIN lessons l ON l.id=s.lesson_id").fetchall())
    assert students and schedule and wait_until(snapshot, 90)[0], "Снимки Neo4j, MongoDB и PostgreSQL расходятся"
    print(f"Состав {group_count} групп совпал для {len(students)} студентов в двух коллекциях MongoDB и в Neo4j.")
    print(f"Совпали все {len(schedule)} связей расписания в цепочках группа → лекция → курс → кафедра.")
    print("Пример иерархии:", db.groups.find_one({"_id": students[0][1]}, {"group": 1, f"students.{students[0][0]}": 1}))
