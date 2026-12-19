"""
API Gateway — единственная внешняя точка входа (HTTPS :8443).
Выдаёт JWT по логину и паролю и пропускает к сервисам ЛР только запросы с действительным токеном и нужным правом.
"""
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from common import CDC_WAIT_SECONDS, JWT_SECRET, JWT_TTL_MIN, LAB_URLS, PBKDF2_ITERATIONS

with open("users.json", encoding="utf-8") as f:
    USERS = json.load(f)                   # логин -> соль, хеш пароля, права (scopes)

app = FastAPI(title="API Gateway лабораторных работ")
http = httpx.AsyncClient(timeout=120)      # один клиент на всё время работы: соединения переиспользуются
bearer = HTTPBearer(auto_error=False)


class Login(BaseModel):
    username: str
    password: str


def password_ok(username: str, password: str) -> bool:
    # Для неизвестного логина хеш тоже считается (с пустым эталоном): по времени ответа
    # нельзя понять, существует ли пользователь.
    user = USERS.get(username, {"salt": "00", "hash": ""})
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(user["salt"]), PBKDF2_ITERATIONS).hex()
    return hmac.compare_digest(digest, user["hash"])      # сравнение за постоянное время


@app.post("/auth/token", summary="Получить JWT")
def login(body: Login):
    if not password_ok(body.username, body.password):
        raise HTTPException(401, "Неверный логин или пароль")
    now = datetime.now(timezone.utc)
    claims = {"sub": body.username, "scope": " ".join(USERS[body.username]["scopes"]),
              "iat": now, "exp": now + timedelta(minutes=JWT_TTL_MIN)}
    return {"access_token": jwt.encode(claims, JWT_SECRET, algorithm="HS256"), "token_type": "bearer",
            "expires_in": JWT_TTL_MIN * 60}


def require_scope(scope: str):
    """Зависимость FastAPI: пропускает запрос, только если JWT действителен и содержит право scope."""
    def check(cred: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if cred is None:
            raise HTTPException(401, "Нужен заголовок Authorization: Bearer <токен>")
        try:
            claims = jwt.decode(cred.credentials, JWT_SECRET, algorithms=["HS256"])   # подпись и срок действия
        except jwt.ExpiredSignatureError:
            raise HTTPException(401, "Срок действия токена истёк")
        except jwt.InvalidTokenError:
            raise HTTPException(401, "Недействительный токен")
        if scope not in claims.get("scope", "").split():
            raise HTTPException(403, f"Нет права «{scope}»")
    return Depends(check)


async def forward(lab: int, path: str, params: dict | None = None, method: str = "GET"):
    """Передать запрос сервису ЛР и вернуть его ответ как есть."""
    try:
        # На подтверждение каждой из трёх операций CDC отводится отдельный интервал.
        timeout = 3 * CDC_WAIT_SECONDS + 15 if path == "/check" else http.timeout
        response = await http.request(method, f"{LAB_URLS[lab]}{path}", params=params, timeout=timeout)
        return JSONResponse(response.json(), status_code=response.status_code)
    except (httpx.HTTPError, ValueError):   # сервис недоступен или ответил не JSON
        raise HTTPException(502, f"Сервис ЛР № {lab} недоступен")


@app.get("/api/v1/lab1/report", dependencies=[require_scope("lab1")],
         summary="ЛР № 1: 10 студентов с минимальной посещаемостью лекций с термином за период")
async def lab1(phrase: str = Query(description="Термин или фраза"),
               from_term: str = Query(description="Начало периода, ГГГГ-N (N = 1 осенний, 2 весенний)"),
               to_term: str = Query(description="Конец периода, ГГГГ-N"),
               limit: int = Query(10, ge=1, le=100)):
    return await forward(1, "/report", {"phrase": phrase, "from_term": from_term, "to_term": to_term, "limit": limit})


@app.get("/api/v1/lab2/report", dependencies=[require_scope("lab2")],
         summary="ЛР № 2: объём аудиторий для лекций курсов семестра с требованиями к техническим средствам")
async def lab2(study_year: int = Query(ge=1, le=6, description="Год обучения (курс)"),
               semester: int = Query(ge=1, le=2, description="1 — осенний, 2 — весенний"),
               equipment: str = Query("", description="Нужное оборудование, например «проектор»")):
    return await forward(2, "/report", {"study_year": study_year, "semester": semester, "equipment": equipment})


@app.get("/api/v1/lab3/report", dependencies=[require_scope("lab3")],
         summary="ЛР № 3: запланированные и прослушанные часы лекций спецдисциплин кафедры по студентам группы за период")
async def lab3(group: str = Query(description="Шифр группы, например ИБ-23"),
               from_term: str = Query(description="Начало периода, ГГГГ-N (N = 1 осенний, 2 весенний)"),
               to_term: str = Query(description="Конец периода, ГГГГ-N")):
    return await forward(3, "/report", {"group": group, "from_term": from_term, "to_term": to_term})


@app.get("/api/v1/lab4/status", dependencies=[require_scope("lab4")], summary="ЛР № 4: состояние коннекторов CDC")
async def lab4_status():
    return await forward(4, "/status")


@app.post("/api/v1/lab4/check", dependencies=[require_scope("lab4")],
          summary="ЛР № 4: создать, изменить и удалить студента в PostgreSQL и проследить доставку в Elasticsearch и Redis")
async def lab4_check():
    return await forward(4, "/check", method="POST")


@app.get("/api/v1/lab5/status", dependencies=[require_scope("lab5")], summary="ЛР № 5. Состояние коннекторов CDC")
async def lab5_status():
    return await forward(5, "/status")


@app.post("/api/v1/lab5/check", dependencies=[require_scope("lab5")],
          summary="ЛР № 5. Проверить создание, перевод и удаление студента в Neo4j и MongoDB")
async def lab5_check():
    return await forward(5, "/check", method="POST")
