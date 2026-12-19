"""Сверка ответа шлюза с независимой выборкой только из PostgreSQL. Запускается в контейнере ЛР."""
from datetime import date
import json
import sys

from neo4j import GraphDatabase
import psycopg

from common import NEO4J_URL, NEO4J_AUTH, PG_DSN, term_of

data = json.load(sys.stdin)

# Контрольный запрос сохраняет группировку по занятиям, но обходит каждого студента.
BY_STUDENT = """
MATCH (c:Course {study_year: $study_year, semester: $semester})<-[:PART_OF]-(l:Lesson {kind: $lecture})
WITH c, l, toLower(trim(l.tech_requirements)) AS requirements
WHERE requirements <> '' AND NOT requirements CONTAINS $no_equipment AND requirements CONTAINS $equipment
MATCH (l)<-[s:SCHEDULED]-(g:Group)
WITH DISTINCT c, l, s.term AS term, toString(s.date) AS day, s.room AS room, g
MATCH (g)<-[:MEMBER_OF]-(st:Student)
RETURN c.code AS course_code, l.id AS lesson_id, l.tech_requirements AS tech_requirements,
       term, day, room, collect(DISTINCT g.code) AS groups, count(DISTINCT st) AS listeners
ORDER BY course_code, lesson_id, day, room
"""


def capacity(conn):
    actual = {}
    for course in data["courses"]:
        assert course["room_capacity"] == max(l["room_capacity"] for l in course["lectures"])
        for lesson in course["lectures"]:
            assert lesson["room_capacity"] == max(s["listeners"] for s in lesson["streams"])
            for stream in lesson["streams"]:
                key = (course["course"]["_id"], lesson["lesson_id"], stream["date"], stream["room"])
                assert key not in actual
                actual[key] = (stream["listeners"], sorted(stream["groups"]), stream["term"])
    rows = conn.execute("""
        SELECT c.code, l.id, s.session_date, s.room, count(DISTINCT st.record_book), array_agg(DISTINCT g.code)
        FROM courses c JOIN lessons l ON l.course_id = c.id JOIN schedule s ON s.lesson_id = l.id
        JOIN study_groups g ON g.id = s.group_id JOIN students st ON st.group_id = g.id
        WHERE c.semester = %s AND c.study_year = %s AND l.lesson_type = 'лекция'
          AND trim(l.tech_requirements) <> '' AND l.tech_requirements NOT ILIKE '%%не требуются%%'
          AND strpos(lower(l.tech_requirements), lower(%s)) > 0
        GROUP BY c.code, l.id, s.session_date, s.room
    """, (data["course_semester"], data["study_year"], data["equipment"].strip())).fetchall()
    expected = {(c, l, day.isoformat(), room): (count, sorted(groups), term_of(day))
                for c, l, day, room, count, groups in rows}
    assert expected == actual, "Расхождение по составу потока или числу слушателей"
    print(f"PostgreSQL и API совпали по всем занятиям ({len(rows)}).")


def hours(conn):
    code = data["group"]["_id"]
    y1, half1 = map(int, data["period"]["from_term"].split("-"))
    y2, half2 = map(int, data["period"]["to_term"].split("-"))
    start = date(y1, 9, 1) if half1 == 1 else date(y1 + 1, 2, 1)
    end = date(y2 + 1, 2 if half2 == 1 else 9, 1)
    actual = {}
    for student in data["students"]:
        rb = student["student"]["record_book"]
        for c in student["courses"]:
            actual[rb, c["course_code"]] = (c["planned_hours"], c["scheduled_hours"], c["attended_hours"])
        for key in ("planned_hours", "scheduled_hours", "attended_hours"):
            assert student[key] == sum(c[key] for c in student["courses"])
    rows = conn.execute("""
        SELECT st.record_book, c.code,
               2 * (SELECT count(*) FROM lessons p WHERE p.course_id = c.id AND p.lesson_type = 'лекция'),
               2 * count(*), 2 * count(*) FILTER (WHERE a.attended)
        FROM study_groups g JOIN students st ON st.group_id = g.id JOIN schedule s ON s.group_id = g.id
        JOIN lessons l ON l.id = s.lesson_id JOIN courses c ON c.id = l.course_id
        LEFT JOIN attendance a ON a.schedule_id = s.id AND a.record_book = st.record_book AND a.term = ANY(%s)
        WHERE g.code = %s AND l.lesson_type = 'лекция' AND c.department_id = g.department_id
          AND c.is_special_discipline AND s.session_date >= %s AND s.session_date < %s
        GROUP BY st.record_book, c.id
    """, (data["period"]["terms"], code, start, end)).fetchall()
    assert {(rb, c): (p, s, a) for rb, c, p, s, a in rows} == actual, "Расхождение в часах"
    pg_step = data["trace"][1]
    assert pg_step["result"]["visits"] == sum(row[4] for row in rows) // 2, "Расхождение в числе посещений"
    assert pg_step["request"]["skipped"] == (not data["courses"])
    students = conn.execute("SELECT record_book FROM students JOIN study_groups g ON g.id=group_id WHERE g.code=%s",
                            (code,)).fetchall()
    assert sorted(s["student"]["record_book"] for s in data["students"]) == sorted(s[0] for s in students)
    print(f"Группа {code}. Совпали состав группы ({len(students)}) и все пары студент–курс ({len(rows)}).")


def operators(plan):
    yield plan
    for child in plan.get("children", []):
        yield from operators(child)


def normalized_streams(rows):
    """Порядок групп в collect() не определён."""
    return [dict(row, groups=sorted(row["groups"])) for row in rows]


with psycopg.connect(PG_DSN) as conn:
    if "study_year" in data:
        capacity(conn)
    else:
        hours(conn)
    if len(data["trace"]) > 1 and not data["trace"][1]["request"].get("skipped"):
        graph, sql = [step["request"] for step in data["trace"][:2]]
        with GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH) as driver:
            profile = driver.execute_query("PROFILE " + graph["cypher"], graph["params"]).summary.profile
            ops = list(operators(profile))
            hits = sum(op["args"]["DbHits"] for op in ops)
            print("PROFILE Neo4j. DB Hits =", hits)
            if "study_year" in data:
                baseline = driver.execute_query("PROFILE " + BY_STUDENT, graph["params"])
                assert normalized_streams(baseline.records) == normalized_streams(data["trace"][0]["result"]), \
                    "Обход студентов и подсчёт по группам дали разные результаты"
                baseline_hits = sum(op["args"]["DbHits"] for op in operators(baseline.summary.profile))
                print(f"Одинаковые результаты. DB Hits по студентам = {baseline_hits}, по группам = {hits}.")
            print("Поиск по индексу:", [op["args"]["Details"] for op in ops if "IndexSeek" in op["operatorType"]])
        for query in sql["sql"].split("\n\n"):
            print("EXPLAIN ANALYZE. Узлы плана PostgreSQL")
            for line, in conn.execute("EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF) " + query, sql["params"]):
                if "rows=" in line or "Execution Time" in line:
                    print(line)
