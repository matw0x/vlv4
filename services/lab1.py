"""
ЛР № 1. 10 студентов с минимальным процентом посещения лекций, содержащих заданный термин или фразу, за период.

  Шаг 1. Elasticsearch — лекции, в теме или содержании которых есть термин (с учётом словоформ);
  Шаг 2. Neo4j         — где и у кого эти лекции проводились за период: блоки «группа + курс»
                         (занятия группы по найденным лекциям и студенты группы);
  Шаг 3. PostgreSQL    — процент посещения этих занятий по отметкам attendance (секции по семестрам), 10 худших;
  Шаг 4. Redis         — полная информация о 10 студентах по номеру зачётной книжки.
"""
import redis
from elasticsearch import Elasticsearch
from fastapi import FastAPI, Query
from neo4j import GraphDatabase

from common import ES_INDEX, ES_URL, LECTURE, NEO4J_AUTH, NEO4J_URL, REDIS_URL, Trace, pg_pool, term_name, terms_between

es = Elasticsearch(ES_URL)
neo4j = GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH)
pg = pg_pool()
rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
app = FastAPI(title="ЛР № 1")

BLOCKS_CYPHER = """
MATCH (g:Group)-[s:SCHEDULED]->(l:Lesson)-[:PART_OF]->(c:Course)
WHERE l.id IN $lesson_ids AND s.term IN $terms
WITH g, c, collect(s.schedule_id) AS sessions, collect(DISTINCT l.id) AS lesson_ids
MATCH (st:Student)-[:MEMBER_OF]->(g)
RETURN g.code AS group_code, c.code AS course_code, sessions, lesson_ids, collect(st.record_book) AS students
"""

ATTENDANCE_SQL = """
SELECT record_book,
       count(*)                                                        AS lectures_total,
       count(*) FILTER (WHERE attended)                                AS lectures_attended,
       round(100.0 * count(*) FILTER (WHERE attended) / count(*), 2)   AS attendance_pct
FROM attendance
WHERE term = ANY(%(terms)s)                -- ключ секционирования: читаются только секции периода
  AND schedule_id = ANY(%(sessions)s)      -- занятия из Neo4j
  AND record_book = ANY(%(students)s)      -- слушатели из Neo4j
GROUP BY record_book
ORDER BY attendance_pct, lectures_total DESC, record_book
LIMIT %(limit)s
"""


def find_lectures(phrase):
    """Шаг 1. Лекции с термином: lesson_id -> курс, тема, фрагмент текста с термином."""
    query = {"bool": {
        "filter": [{"term": {"lesson_type": LECTURE}}],
        "must": [{"multi_match": {"query": phrase, "type": "phrase", "fields": ["topic^2", "content"]}}],
    }}
    hits = es.search(index=ES_INDEX, query=query, size=1000,
                     highlight={"fields": {"content": {}, "topic": {}}, "pre_tags": ["[["], "post_tags": ["]]"]})["hits"]["hits"]
    lectures = {}
    for hit in hits:
        doc, highlight = hit["_source"], hit.get("highlight", {})
        lectures[doc["lesson_id"]] = {"lesson_id": doc["lesson_id"], "course": f"{doc['course_code']} «{doc['course_name']}»",
                                      "topic": doc["topic"], "score": round(hit["_score"], 2),
                                      "fragment": (highlight.get("content") or highlight.get("topic"))[0]}
    return query, lectures


def find_blocks(lesson_ids, terms):
    """Шаг 2. Блоки «группа + курс»: занятия группы по найденным лекциям за период и студенты группы."""
    return [r.data() for r in neo4j.execute_query(BLOCKS_CYPHER, lesson_ids=lesson_ids, terms=terms).records]


def worst_attendance(terms, sessions, students, limit):
    """Шаг 3. Процент посещения по отметкам attendance, limit студентов с минимальным процентом."""
    params = {"terms": terms, "sessions": sessions, "students": students, "limit": limit}
    with pg.connection() as conn:
        return params, conn.execute(ATTENDANCE_SQL, params).fetchall()


def student_cards(record_books):
    """Шаг 4. Карточки студентов из Redis — одним пакетом команд."""
    pipe = rds.pipeline()
    for rb in record_books:
        pipe.hgetall(f"student:{rb}")
    return dict(zip(record_books, pipe.execute()))


@app.get("/report")
def report(phrase: str = Query(min_length=2, max_length=200, description="Термин или фраза"),
           from_term: str = Query(description="Начало периода, ГГГГ-N (N = 1 осенний, 2 весенний)"),
           to_term: str = Query(description="Конец периода, ГГГГ-N"),
           limit: int = Query(10, ge=1, le=100)):
    phrase = phrase.strip()
    terms = terms_between(from_term, to_term)
    period = {"from_term": from_term, "to_term": to_term, "terms": terms,
              "description": f"{term_name(from_term)} — {term_name(to_term)}"}
    answer = {"phrase": phrase, "period": period, "students": [], "trace": Trace()}
    trace = answer["trace"]

    trace.start()
    es_query, lectures = find_lectures(phrase)
    trace.add("Elasticsearch", es_query, list(lectures.values()))
    if not lectures:
        return answer | {"message": "Лекции с таким термином не найдены"}

    trace.start()
    blocks = find_blocks(list(lectures), terms)
    trace.add("Neo4j", BLOCKS_CYPHER.strip(), blocks)
    if not blocks:
        return answer | {"message": "За период эти лекции не проводились"}

    trace.start()
    sessions = sorted({s for b in blocks for s in b["sessions"]})
    students = sorted({st for b in blocks for st in b["students"]})
    params, rows = worst_attendance(terms, sessions, students, limit)
    trace.add("PostgreSQL", {"sql": ATTENDANCE_SQL.strip(), "params": params}, rows)

    trace.start()
    cards = student_cards([r["record_book"] for r in rows])
    trace.add("Redis", [f"HGETALL student:{r['record_book']}" for r in rows], cards)

    # лекции с термином, которые были у студента: из блоков его группы
    lessons_of = {}
    for b in blocks:
        for st in b["students"]:
            lessons_of.setdefault(st, set()).update(b["lesson_ids"])
    for rank, r in enumerate(rows, start=1):
        answer["students"].append({
            "rank": rank,
            "student": cards[r["record_book"]],
            "attendance_pct": r["attendance_pct"],
            "lectures_attended": r["lectures_attended"],
            "lectures_total": r["lectures_total"],
            "period": period["description"],
            "term_in_lectures": [{k: lectures[i][k] for k in ("course", "topic", "fragment")} for i in sorted(lessons_of[r["record_book"]])],
        })
    return answer
