"""Добавить пользователя шлюза: python3 services/add_user.py <логин> <пароль> [право ...]"""
import hashlib
import json
import os
import sys

PBKDF2_ITERATIONS = 200_000

path = os.path.join(os.path.dirname(__file__), "users.json")
username, password, scopes = sys.argv[1], sys.argv[2], sys.argv[3:]

users = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
salt = os.urandom(16)
users[username] = {
    "salt": salt.hex(),
    "hash": hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS).hex(),
    "scopes": scopes,
}
json.dump(users, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(f"Пользователь {username} сохранён, права: {scopes or 'нет'}")
