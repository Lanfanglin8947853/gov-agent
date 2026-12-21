"""FastAPI 入口（支持桌面 Web、Android 原生 App 与 iOS 客户端跨域接入）。"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .api import chat, routes
from .auth import ensure_admin
from .rag.retriever import get_index
from .settings import APP_NAME, STATIC_DIR

app = FastAPI(title=f"{APP_NAME} API", version="0.2.0")

# 允许 Capacitor Android (http://localhost / https://localhost) 与 iOS (capacitor://localhost) 跨域调用
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(routes.router)
app.include_router(chat.router)


@app.on_event("startup")
def _startup():
    db.init_db()
    ensure_admin()
    idx = get_index()
    print(f"[startup] 知识库 ready={idx.ready}" + (f"，{len(idx.docs)} 条，加载 {idx.load_time:.1f}s" if idx.ready else ""))


@app.get("/api/health")
def health():
    return {"ok": True, "app_name": APP_NAME}


if STATIC_DIR.exists():
    if (STATIC_DIR / "assets").exists():
        app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = STATIC_DIR / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")
else:
    @app.get("/")
    def no_frontend():
        return JSONResponse({"msg": "前端尚未构建，请访问 /docs 查看接口"})
