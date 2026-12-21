"""SQLite 数据层：用户、会话、消息与路由计费审计日志（含阶段四平滑字段迁移）。"""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager

from .settings import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chats_user ON chats(user_id, updated_at);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    chat_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_msg_chat ON messages(chat_id, created_at);
-- 调用日志：每次请求一行，用于性能、双维成本与多模型路由审计分析
CREATE TABLE IF NOT EXISTS call_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT, chat_id TEXT, message_id TEXT,
    model_id TEXT, route_reason TEXT, scenario TEXT,
    use_kb INTEGER, has_image INTEGER,
    prompt_tokens INTEGER, completion_tokens INTEGER,
    ttft REAL, total_time REAL, cost REAL,
    status TEXT, error TEXT,
    created_at REAL NOT NULL,
    strategy TEXT DEFAULT 'manual',
    initial_model TEXT DEFAULT '',
    escalated INTEGER DEFAULT 0,
    escalation_reason TEXT DEFAULT '',
    orchestration TEXT DEFAULT 'direct_rag',
    difficulty TEXT DEFAULT 'easy',
    gpu_cost REAL DEFAULT 0.0,
    router_cost REAL DEFAULT 0.0
);
"""

STAGE4_NEW_COLS = [
    ("strategy", "TEXT DEFAULT 'manual'"),
    ("initial_model", "TEXT DEFAULT ''"),
    ("escalated", "INTEGER DEFAULT 0"),
    ("escalation_reason", "TEXT DEFAULT ''"),
    ("orchestration", "TEXT DEFAULT 'direct_rag'"),
    ("difficulty", "TEXT DEFAULT 'easy'"),
    ("gpu_cost", "REAL DEFAULT 0.0"),
    ("router_cost", "REAL DEFAULT 0.0"),
]


@contextmanager
def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db():
    with conn() as c:
        c.executescript(SCHEMA)
        existing_cols = {r["name"] for r in c.execute("PRAGMA table_info(call_logs)").fetchall()}
        for col_name, col_def in STAGE4_NEW_COLS:
            if col_name not in existing_cols:
                c.execute(f"ALTER TABLE call_logs ADD COLUMN {col_name} {col_def}")


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> float:
    return time.time()


def row_to_dict(r):
    if r is None:
        return None
    d = dict(r)
    if "meta" in d and isinstance(d["meta"], str):
        d["meta"] = json.loads(d["meta"] or "{}")
    return d
