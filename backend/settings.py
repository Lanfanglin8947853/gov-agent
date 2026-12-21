"""全局配置：从环境变量和 models.yaml 读取。"""
import os
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BACKEND_DIR.parent
DATA_DIR = PROJECT_DIR / "data"
RUNTIME_DIR = PROJECT_DIR / "runtime"
UPLOAD_DIR = RUNTIME_DIR / "uploads"
INDEX_DIR = DATA_DIR / "indexes"
STATIC_DIR = BACKEND_DIR / "static"
DB_PATH = RUNTIME_DIR / "gov_agent.db"

for d in (RUNTIME_DIR, UPLOAD_DIR, INDEX_DIR):
    d.mkdir(parents=True, exist_ok=True)


def _load_env_file():
    env_file = PROJECT_DIR / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env_file()

import secrets

JWT_SECRET = os.environ.get("JWT_SECRET") or secrets.token_hex(32)
JWT_EXPIRE_HOURS = int(os.environ.get("JWT_EXPIRE_HOURS") or "72")
ADMIN_USER = os.environ.get("ADMIN_USER") or "admin"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "admin123"
APP_NAME = os.environ.get("APP_NAME") or "政务智能助手"

with open(BACKEND_DIR / "config" / "models.yaml", encoding="utf-8") as f:
    MODEL_CFG = yaml.safe_load(f)

MODELS = {m["id"]: m for m in MODEL_CFG["models"]}
DEFAULT_MODEL = MODEL_CFG.get("default_model")
VISION_FALLBACK = MODEL_CFG.get("vision_fallback")
EMBED_CFG = MODEL_CFG["embedding"]
RERANK_CFG = MODEL_CFG["reranker"]
