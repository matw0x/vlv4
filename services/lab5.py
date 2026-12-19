"""ЛР № 5. Сверка графа, плоского документа и состава обеих групп при переводе студента."""
from fastapi import FastAPI
from neo4j import GraphDatabase
from pymongo import MongoClient

from cdc import run_check, status
from common import CDC_MONGO_DB, MONGO_URL, NEO4J_AUTH, NEO4J_URL

graph = GraphDatabase.driver(NEO4J_URL, auth=NEO4J_AUTH)
db = MongoClient(MONGO_URL)[CDC_MONGO_DB]
app = FastAPI(title="ЛР № 5")
app.get("/status")(status)

MEMBERSHIP = """
MATCH (s:CdcStudent {record_book: $rb})
OPTIONAL MATCH (s)-[:MEMBER_OF]->(g:CdcGroup)
RETURN s.email AS email, g.id AS group_id, g.code AS group_code
"""


def probe(rb, groups, expected):
    ids = [g["id"] for g in groups]
    codes = {g["id"]: g["code"] for g in groups}
    links = [r.data() for r in graph.execute_query(MEMBERSHIP, rb=rb).records]
    student = db.students.find_one({"_id": {"record_book": rb}}, {"_id": 0, "email": 1, "group_id": 1})
    docs = list(db.groups.find({"_id": {"$in": ids}}, {"group.code": 1, f"students.{rb}": 1}))
    metadata = {d["_id"]: d.get("group", {}).get("code") for d in docs}
    members = {d["_id"]: d["students"][rb]["email"] for d in docs if rb in d.get("students", {})}
    card = {"group_id": expected["group_id"], "email": expected["email"]} if expected else None
    target_links = [card | {"group_code": codes[card["group_id"]]}] if card else []
    target_members = {card["group_id"]: card["email"]} if card else {}
    return {"neo4j": {"delivered": links == target_links, "links": links},
            "mongo_students": {"delivered": student == card, "student": student},
            "mongo_groups": {"delivered": metadata == codes and members == target_members,
                             "groups": metadata, "membership": members}}


@app.post("/check")
def check():
    return run_check(probe, transfer=True)
