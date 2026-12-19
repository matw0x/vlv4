"""Наглядный вывод ответов API в журналы тестирования: python3 tests/show.py <режим> < ответ.json"""
import base64
import json
import sys

mode, raw = sys.argv[1], sys.stdin.read()
if mode == "token":                                   # на входе сам токен, а не JSON
    payload = raw.strip().split(".")[1]
    print("Содержимое (payload) токена:", base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode())
    sys.exit()
data = json.loads(raw)
if "detail" in data:                                  # ошибка API
    print(data)
    sys.exit(1)


def short(value, n=110):
    text = " ".join(json.dumps(value, ensure_ascii=False).split()) if not isinstance(value, str) else " ".join(value.split())
    return text if len(text) <= n else text[:n] + "…"


def steps():
    """Последовательность исполнения: шаг, хранилище, время, запрос, размер результата."""
    for t in data["trace"]:
        size = len(t["result"]) if isinstance(t["result"], (list, dict)) else 1
        print(f"\n--- Шаг {t['step']}. {t['store']} ({t['ms']} мс, записей в результате: {size})")
        request = t["request"]
        if isinstance(request, dict) and ("sql" in request or "cypher" in request):
            language = "sql" if "sql" in request else "cypher"
            print(f"{language.upper()}:\n   " + "\n   ".join(request[language].splitlines()))
            print("Параметры:", short({k: v for k, v in request.items() if k != language}, 300))
        else:
            print("Запрос:", short(request, 400))
        result = t["result"]
        items = list(result.items()) if isinstance(result, dict) else result
        for item in items[:8]:
            print("  ", short(item, 160))
        if len(items) > 8:
            print(f"   … ещё {len(items) - 8}")
    print()


if mode == "lab1":
    steps()
    print(f">>> Отчёт. Термин «{data['phrase']}»; период: {data['period']['description']} ({', '.join(data['period']['terms'])})")
    for s in data["students"]:
        st = s["student"]
        print(f"{s['rank']:>2}. {st['full_name']} ({st['record_book']}) — посещено {s['lectures_attended']} из "
              f"{s['lectures_total']} лекций, {s['attendance_pct']} %")
        print(f"    {st['birth_date']}, {st['email']}; группа {st['group_code']} ({st['admission_year']}), "
              f"{st['specialty_code']} {st['specialty_name']}; {st['department_name']}, {st['university']}")
        for x in s["term_in_lectures"]:
            print(f"      - {x['course']}: лекция «{x['topic']}»")

elif mode == "lab1-short":
    if not data["trace"]:
        print(data)
    print("Лекций с термином (Elasticsearch):", len(data["trace"][0]["result"]))
    for r in data["trace"][0]["result"][:5]:
        print(f"  {r['course']}: «{r['topic']}» — …{r['fragment']}…")
    if len(data["trace"]) > 1:
        print("Блоки «группа + курс» (Neo4j):", [f"{b['group_code']} {b['course_code']}" for b in data["trace"][1]["result"]])
    print(f"Студентов в отчёте: {len(data['students'])}" + (f" ({data['message']})" if data.get("message") else ""))
    for s in data["students"][:3]:
        print(f"  {s['rank']}. {s['student']['full_name']} ({s['student']['group_code']}) — "
              f"{s['lectures_attended']} из {s['lectures_total']}, {s['attendance_pct']} %")

elif mode == "lab2":
    steps()
    print(f">>> Отчёт. Год обучения {data['study_year']}, семестр {data['semester']} (семестр обучения "
          f"{data['course_semester']}), оборудование: «{data['equipment'] or 'любое'}»")
    if data.get("message"):
        print(data["message"])
    for c in data["courses"]:
        course = c["course"]
        print(f"\nКурс {course['_id']} «{course['name']}» — {course['department']['name']}, {course['institute']}, "
              f"{course['university']}; спецдисциплина: {'да' if course['is_special_discipline'] else 'нет'}")
        print(f"  {course['description']}")
        print(f"  НЕОБХОДИМЫЙ ОБЪЁМ АУДИТОРИИ: {c['room_capacity']} мест")
        for lec in c["lectures"]:
            streams = "; ".join(f"{s['date']} {s['room']}: {'+'.join(s['groups'])} = {s['listeners']} чел." for s in lec["streams"])
            print(f"    Лекция {lec['number']} «{lec['topic']}» — {lec['room_capacity']} мест ({streams})")
            print(f"        ТСО: {lec['tech_requirements']}")

elif mode == "lab3":
    steps()
    g = data["group"]
    print(f">>> Отчёт. Группа {g['_id']} (набор {g['admission_year']}), {g['specialty']['code']} {g['specialty']['name']}; "
          f"{g['department']['name']}, {g['institute']}, {g['university']} ({g['city']})")
    print(f"Период: {data['period']['description']} ({', '.join(data['period']['terms'])}); 1 лекция = {data['hours_per_lecture']} ч")
    for c in data["courses"]:
        print(f"  Курс {c['course_code']} «{c['course_name']}» (семестр {c['semester']}, {c['study_year']}-й год): "
              f"по программе {c['planned_hours']} ч, по расписанию {c['scheduled_hours']} ч")
    for s in data["students"]:
        st = s["student"]
        hours = "; ".join(f"{c['course_code']} {c['attended_hours']}/{c['planned_hours']}" for c in s["courses"])
        print(f"  {st['record_book']} {st['full_name']:<34} прослушано {s['attended_hours']:>3} из {s['planned_hours']:>3} ч ({hours})")

elif mode in ("lab4-status", "lab5-status"):
    for name, s in data.items():
        print(f"{name:<20} {s['type']:<7} коннектор: {s['connector']:<8} задачи: {s['tasks']}")

    names = {"postgres-source", "elasticsearch-sink", "redis-sink"} if mode == "lab4-status" else {
        "postgres-source", "neo4j-sink", "mongo-students-sink", "mongo-groups-sink"}
    assert names <= data.keys()
    for name in names:
        assert data[name]["connector"] == "RUNNING" and set(data[name]["tasks"]) == {"RUNNING"}, name

elif mode in ("lab4", "lab5"):
    print(f"Тестовый студент: {data['student']}; все изменения доставлены: {'да' if data['all_delivered'] else 'НЕТ'}")
    for t in data["trace"]:
        r = t["result"]
        print(f"\n--- Шаг {t['step']}. {t['store']}: {t['request']['sql']}")
        print(f"    PostgreSQL: {short(t['request']['postgresql_row'], 200)}")
        print(f"    Параметры: {t['request']['params']}")
        print(f"    Время ожидания: {r['seconds']} с")
        for store, value in r.items():
            if store != "seconds":
                print(f"    {store}: {short(value, 360)}")
    assert data["all_delivered"] and [t["store"] for t in data["trace"]] == ["Create", "Update", "Delete"]
