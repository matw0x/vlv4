"""ЛР № 4. Сверка Elasticsearch и Redis с первичным источником через Kafka Connect."""
import json

import redis
from elasticsearch import Elasticsearch
from fastapi import FastAPI

from cdc import run_check, status
from common import CDC_ES_INDEX, CDC_REDIS_PREFIX, ES_URL, REDIS_URL

es = Elasticsearch(ES_URL)
rds = redis.Redis.from_url(REDIS_URL, decode_responses=True)
app = FastAPI(title="ЛР № 4")
app.get("/status")(status)


def probe(rb, groups, expected):
    doc = es.options(ignore_status=404).get(index=CDC_ES_INDEX, id=rb)
    source = doc.get("_source")
    value = rds.get(CDC_REDIS_PREFIX + rb)
    cached = json.loads(value) if value else {}
    if expected is None:
        es_ok = doc.get("found") is False
        redis_ok = value is None
    else:
        es_ok = bool(source) and source.get("record_book") == rb and source.get("email") == expected["email"]
        redis_ok = cached.get("record_book") == rb and cached.get("email") == expected["email"]
    return {"elasticsearch": {"delivered": es_ok, "email": (source or {}).get("email")},
            "redis": {"delivered": redis_ok, "value": value}}


@app.post("/check")
def check():
    return run_check(probe)
