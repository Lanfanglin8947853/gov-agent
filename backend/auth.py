"""账号与鉴权：PBKDF2 密码哈希 + JWT。不开放注册，由管理员创建账号。"""
import hashlib
import hmac
import os
import time

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db
from .settings import ADMIN_PASSWORD, ADMIN_USER, JWT_EXPIRE_HOURS, JWT_SECRET

_bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2${salt.hex()}${h.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
    return hmac.compare_digest(calc.hex(), h)


def create_user(username: str, password: str, role: str = "user"):
    with db.conn() as c:
        c.execute(
            "INSERT INTO users(id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
            (db.new_id(), username, hash_password(password), role, db.now()),
        )


def ensure_admin():
    with db.conn() as c:
        r = c.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone()
    if not r:
        create_user(ADMIN_USER, ADMIN_PASSWORD, "admin")


def issue_token(user) -> str:
    payload = {"sub": user["id"], "name": user["username"], "role": user["role"],
               "exp": int(time.time()) + JWT_EXPIRE_HOURS * 3600}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def current_user(cred: HTTPAuthorizationCredentials = Depends(_bearer)):
    if not cred:
        raise HTTPException(401, "未登录")
    try:
        p = jwt.decode(cred.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "登录已失效，请重新登录")
    return {"id": p["sub"], "username": p["name"], "role": p["role"]}


def require_admin(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    return user
