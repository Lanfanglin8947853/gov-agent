"""登录、会话、模型、文件、知识库、专报导出、阶段三预置资源与管理接口。"""
import io
import json
import plistlib
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from .. import db, llm
from ..auth import create_user, current_user, issue_token, require_admin, verify_password
from ..rag.retriever import get_index, reload_index
from ..router.pricing import get_pricing_table
from ..router.router import STRATEGY_LABELS
from ..settings import APP_NAME, DATA_DIR, DEFAULT_MODEL, MODELS, PROJECT_DIR, STATIC_DIR, UPLOAD_DIR
from ..tools.report_gen import REPORT_DIR
from ..tools.vision_tool import resolve_image_path

router = APIRouter(prefix="/api")

MOBILE_DIST_DIR = PROJECT_DIR / "mobile_dist"
MOBILE_DIST_DIR.mkdir(parents=True, exist_ok=True)


# ---------------- 登录 ----------------
class LoginReq(BaseModel):
    username: str
    password: str


@router.post("/auth/login")
def login(req: LoginReq):
    with db.conn() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (req.username,)).fetchone()
    if not u or not verify_password(req.password, u["password_hash"]):
        raise HTTPException(401, "用户名或密码错误")
    return {"token": issue_token(u), "user": {"id": u["id"], "username": u["username"], "role": u["role"]}}


@router.get("/auth/me")
def me(user=Depends(current_user)):
    return user


@router.get("/config")
def app_config():
    return {
        "app_name": APP_NAME,
        "default_model": "auto",
        "fallback_model": DEFAULT_MODEL,
        "default_strategy": "cascade",
        "strategies": [{"id": k, "label": v} for k, v in STRATEGY_LABELS.items() if k != "manual"],
    }


# ---------------- 模型 ----------------
@router.get("/models")
async def list_models(user=Depends(current_user)):
    out = []
    for mid, m in MODELS.items():
        out.append({
            "id": mid,
            "name": m["name"],
            "role": m.get("role", ""),
            "vision": m.get("vision", False),
            "tools": m.get("tools", False),
            "thinking": m.get("thinking", False),
            "online": await llm.health(mid),
            "price_in": m.get("price_in"),
            "price_out": m.get("price_out"),
        })
    return out


# ---------------- 会话 ----------------
@router.get("/chats")
def list_chats(user=Depends(current_user)):
    with db.conn() as c:
        rows = c.execute(
            "SELECT id, title, updated_at FROM chats WHERE user_id=? ORDER BY updated_at DESC LIMIT 200",
            (user["id"],),
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/chats/{chat_id}")
def get_chat(chat_id: str, user=Depends(current_user)):
    with db.conn() as c:
        chat = c.execute("SELECT * FROM chats WHERE id=? AND user_id=?", (chat_id, user["id"])).fetchone()
        if not chat:
            raise HTTPException(404, "会话不存在")
        msgs = c.execute("SELECT * FROM messages WHERE chat_id=? ORDER BY created_at", (chat_id,)).fetchall()
    return {**dict(chat), "messages": [db.row_to_dict(m) for m in msgs]}


class RenameReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=60)


@router.patch("/chats/{chat_id}")
def rename_chat(chat_id: str, req: RenameReq, user=Depends(current_user)):
    with db.conn() as c:
        c.execute("UPDATE chats SET title=? WHERE id=? AND user_id=?", (req.title, chat_id, user["id"]))
    return {"ok": True}


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: str, user=Depends(current_user)):
    with db.conn() as c:
        r = c.execute("DELETE FROM chats WHERE id=? AND user_id=?", (chat_id, user["id"]))
        if r.rowcount:
            c.execute("DELETE FROM messages WHERE chat_id=?", (chat_id,))
    return {"ok": True}


# ---------------- 文件（图片 + Excel/CSV 表格）与内置材料样例 ----------------
ALLOWED_IMG = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
ALLOWED_TABLE = {".csv", ".xlsx", ".xls"}


def _normalize_mobile_photo(raw_bytes: bytes, ext: str) -> tuple[bytes, str]:
    """针对手机相机直拍照片：自动执行 EXIF 正向旋转矫正并限制超大边长至 2048px，提升多模态识别精度与速度。"""
    if ext == ".gif":
        return raw_bytes, ext
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            transposed = ImageOps.exif_transpose(img)
            im = transposed if transposed is not None else img
            need_resize = max(im.size) > 2048
            has_exif_orient = bool(img.getexif().get(0x0112, 1) != 1)
            if not need_resize and not has_exif_orient:
                return raw_bytes, ext
            if need_resize:
                im.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            if ext in (".jpg", ".jpeg"):
                if im.mode not in ("RGB", "L"):
                    im = im.convert("RGB")
                im.save(buf, format="JPEG", quality=88, optimize=True)
                return buf.getvalue(), ".jpg"
            im.save(buf, format="PNG", optimize=True)
            return buf.getvalue(), ".png"
    except Exception:
        return raw_bytes, ext


@router.post("/files")
async def upload(file: UploadFile = File(...), user=Depends(current_user)):
    orig_name = file.filename or "upload.png"
    ext = "." + orig_name.rsplit(".", 1)[-1].lower() if "." in orig_name else ""
    if ext not in ALLOWED_IMG and ext not in ALLOWED_TABLE:
        raise HTTPException(400, "支持上传图片（png/jpg/webp/bmp/gif）或数据表格（xlsx/xls/csv）")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "单个附件大小不能超过 15MB")
    fid = uuid.uuid4().hex
    kind = "image" if ext in ALLOWED_IMG else "table"
    if kind == "image":
        data, ext = _normalize_mobile_photo(data, ext)
    (UPLOAD_DIR / f"{fid}{ext}").write_bytes(data)
    (UPLOAD_DIR / f"{fid}.meta.json").write_text(
        json.dumps({"id": fid, "name": orig_name, "kind": kind, "ext": ext}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"id": fid, "name": orig_name, "kind": kind, "url": f"/api/files/{fid}"}


@router.get("/files/{fid}")
def get_file(fid: str):
    # 1. 支持内置多模态样例图 ID（如 sample_food_permit）
    sample_p = resolve_image_path(fid)
    if sample_p and sample_p.exists():
        return FileResponse(sample_p)
    # 2. 用户上传的图片或表格文件
    if not fid.isalnum():
        raise HTTPException(400)
    files = [p for p in UPLOAD_DIR.glob(f"{fid}.*") if not p.name.endswith(".meta.json")]
    if not files:
        raise HTTPException(404)
    return FileResponse(files[0])


# ---------------- 阶段三预置数据集、样例与生成专报导出 ----------------
@router.get("/stage3/presets")
def stage3_presets(user=Depends(current_user)):
    ds_manifest = DATA_DIR / "gov_datasets" / "manifest.json"
    sm_manifest = DATA_DIR / "gov_samples" / "manifest.json"
    datasets = json.loads(ds_manifest.read_text(encoding="utf-8")) if ds_manifest.exists() else []
    for d in datasets:
        d["excel_url"] = f"/api/datasets/{d['table']}/excel"
    samples = json.loads(sm_manifest.read_text(encoding="utf-8")) if sm_manifest.exists() else []
    for s in samples:
        s["url"] = f"/api/files/{s['id']}"
    return {"datasets": datasets, "samples": samples}


@router.get("/datasets/{table_name}/excel")
def download_builtin_dataset_excel(table_name: str):
    if not table_name.replace("_", "").isalnum():
        raise HTTPException(400)
    p = DATA_DIR / "gov_datasets" / f"{table_name}.xlsx"
    if not p.exists():
        raise HTTPException(404, "数据集文件不存在")
    return FileResponse(
        p,
        filename=f"{table_name}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _check_report_dir(rid: str):
    if not rid.isalnum():
        raise HTTPException(400, "无效的报表编号")
    rdir = REPORT_DIR / rid
    if not rdir.exists():
        raise HTTPException(404, "政务专报不存在或已清理")
    return rdir


@router.get("/reports/{rid}")
def get_report_meta(rid: str):
    rdir = _check_report_dir(rid)
    p = rdir / "report.json"
    if not p.exists():
        raise HTTPException(404)
    return json.loads(p.read_text(encoding="utf-8"))


@router.get("/reports/{rid}/view")
def view_report_html(rid: str):
    rdir = _check_report_dir(rid)
    p = rdir / "report.html"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="text/html; charset=utf-8")


@router.get("/reports/{rid}/excel")
def download_report_excel(rid: str):
    rdir = _check_report_dir(rid)
    p = rdir / f"{rid}.xlsx"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(
        p,
        filename=f"gov_report_{rid}.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.get("/reports/{rid}/word")
def download_report_word(rid: str):
    rdir = _check_report_dir(rid)
    p = rdir / f"{rid}.docx"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(
        p,
        filename=f"gov_report_{rid}.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


# ---------------- 知识库 ----------------
@router.get("/kb/info")
def kb_info(user=Depends(current_user)):
    idx = get_index()
    if not idx.ready:
        return {"ready": False}
    m = idx.manifest
    cats = {}
    for f in m["files"]:
        cats[f["category"]] = cats.get(f["category"], 0) + 1
    return {
        "ready": True,
        "laws": m["laws"],
        "articles": m["articles"],
        "built_at": m["built_at"],
        "source": m["source"],
        "commit": m["commit"],
        "categories": cats,
    }


@router.get("/kb/laws")
def kb_laws(q: str = "", user=Depends(current_user)):
    idx = get_index()
    if not idx.ready:
        return []
    out = [
        {"law": f["law"], "category": f["category"], "version_date": f["version_date"], "articles": f["articles"]}
        for f in idx.manifest["files"]
        if q in f["law"]
    ]
    return out[:300]


class SearchReq(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    k: int = Field(8, ge=1, le=20)
    use_vector: bool = True
    use_rerank: bool = True


@router.post("/kb/search")
async def kb_search(req: SearchReq, user=Depends(current_user)):
    idx = get_index()
    if not idx.ready:
        raise HTTPException(400, "知识库尚未构建")
    return await idx.search(req.query, k=req.k, use_vector=req.use_vector, use_rerank=req.use_rerank)


@router.get("/kb/article")
def kb_article(law: str, article: str, user=Depends(current_user)):
    idx = get_index()
    d = idx.get(law, article) if idx.ready else None
    if not d:
        raise HTTPException(404, "条文不存在")
    return d


# ---------------- 管理 ----------------
class NewUser(BaseModel):
    username: str = Field(..., min_length=2, max_length=32)
    password: str = Field(..., min_length=6, max_length=64)
    role: str = "user"


@router.get("/admin/users")
def admin_users(admin=Depends(require_admin)):
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT id, username, role, created_at FROM users").fetchall()]


@router.post("/admin/users")
def admin_create_user(req: NewUser, admin=Depends(require_admin)):
    try:
        create_user(req.username, req.password, "admin" if req.role == "admin" else "user")
    except Exception:
        raise HTTPException(400, "用户名已存在")
    return {"ok": True}


@router.post("/admin/kb/reload")
def admin_reload(admin=Depends(require_admin)):
    idx = reload_index()
    return {"ready": idx.ready}


@router.get("/admin/stats")
def admin_stats(admin=Depends(require_admin)):
    with db.conn() as c:
        rows = c.execute(
            """SELECT model_id, COUNT(*) n, AVG(ttft) ttft, AVG(total_time) t,
                      SUM(prompt_tokens) pt, SUM(completion_tokens) ct, SUM(cost) cost,
                      SUM(status='error') errors FROM call_logs GROUP BY model_id"""
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------- 评测看板 ----------------
@router.get("/eval/summary")
def eval_summary(user=Depends(current_user)):
    p = PROJECT_DIR / "docs" / "STAGE2_SUMMARY.json"
    if not p.exists():
        return {"ready": False}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {"ready": True, **data}


# ---------------- 阶段四：路由、计费与任务编排看板 ----------------
@router.get("/router/pricing")
def router_pricing(user=Depends(current_user)):
    return get_pricing_table()


@router.get("/router/eval")
def router_eval_summary(user=Depends(current_user)):
    p = PROJECT_DIR / "docs" / "STAGE4_SUMMARY.json"
    if not p.exists():
        return {"ready": False}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {"ready": True, **data}


@router.get("/router/stats")
def router_live_stats(user=Depends(current_user)):
    with db.conn() as c:
        total_row = c.execute(
            """SELECT COUNT(*) total,
                      COALESCE(SUM(prompt_tokens), 0) pt,
                      COALESCE(SUM(completion_tokens), 0) ct,
                      COALESCE(SUM(cost), 0) token_cost,
                      COALESCE(SUM(gpu_cost), 0) gpu_cost,
                      COALESCE(SUM(router_cost), 0) router_cost,
                      COALESCE(SUM(escalated), 0) escalated_cnt,
                      AVG(total_time) avg_time
               FROM call_logs"""
        ).fetchone()
        by_model = [
            dict(r)
            for r in c.execute(
                """SELECT model_id, COUNT(*) calls,
                          AVG(ttft) avg_ttft, AVG(total_time) avg_time,
                          COALESCE(SUM(prompt_tokens), 0) pt,
                          COALESCE(SUM(completion_tokens), 0) ct,
                          COALESCE(SUM(cost), 0) token_cost,
                          COALESCE(SUM(gpu_cost), 0) gpu_cost
                   FROM call_logs GROUP BY model_id ORDER BY calls DESC"""
            ).fetchall()
        ]
        by_strategy = [
            dict(r)
            for r in c.execute(
                """SELECT COALESCE(NULLIF(strategy, ''), 'manual') strategy,
                          COUNT(*) calls,
                          COALESCE(SUM(escalated), 0) escalated_cnt,
                          AVG(total_time) avg_time,
                          COALESCE(SUM(cost), 0) token_cost,
                          COALESCE(SUM(gpu_cost), 0) gpu_cost
                   FROM call_logs GROUP BY strategy ORDER BY calls DESC"""
            ).fetchall()
        ]
        by_orch = [
            dict(r)
            for r in c.execute(
                """SELECT COALESCE(NULLIF(orchestration, ''), 'direct_rag') orchestration,
                          COUNT(*) calls, AVG(total_time) avg_time,
                          COALESCE(SUM(cost), 0) token_cost
                   FROM call_logs GROUP BY orchestration ORDER BY calls DESC"""
            ).fetchall()
        ]
        recent = [
            dict(r)
            for r in c.execute(
                """SELECT id, model_id, initial_model, strategy, orchestration, difficulty,
                          scenario, route_reason, escalated, escalation_reason,
                          prompt_tokens, completion_tokens, ttft, total_time,
                          cost, gpu_cost, router_cost, status, created_at
                   FROM call_logs ORDER BY id DESC LIMIT 30"""
            ).fetchall()
        ]
    return {
        "summary": dict(total_row) if total_row else {},
        "by_model": by_model,
        "by_strategy": by_strategy,
        "by_orchestration": by_orch,
        "recent": recent,
        "pricing": get_pricing_table(),
    }


# ---------------- 移动端分发中心（Android APK 下载 + iOS 免签桌面 WebClip 描述文件） ----------------
@router.get("/mobile/info")
def mobile_dist_info(request: Request):
    apk_path = MOBILE_DIST_DIR / "gov-agent-android.apk"
    base = str(request.base_url).rstrip("/")
    return {
        "app_name": APP_NAME,
        "server_url": base,
        "android_ready": apk_path.exists(),
        "android_size_mb": round(apk_path.stat().st_size / (1024 * 1024), 2) if apk_path.exists() else 0.0,
        "android_download_url": "/api/mobile/android.apk",
        "ios_profile_url": "/api/mobile/ios.mobileconfig",
        "ios_pwa_supported": True,
        "capacitor_ios_project": True,
    }


@router.get("/mobile/android.apk")
def download_android_apk():
    apk_path = MOBILE_DIST_DIR / "gov-agent-android.apk"
    if not apk_path.exists():
        raise HTTPException(404, "Android 安装包尚未同步至服务器 mobile_dist/gov-agent-android.apk")
    return FileResponse(
        apk_path,
        filename="GovAgent-政务智能助手.apk",
        media_type="application/vnd.android.package-archive",
    )


@router.get("/mobile/ios.mobileconfig")
def download_ios_webclip_profile(request: Request, server_url: str = ""):
    """动态生成 Apple 官方规范的 iOS 全屏桌面 WebClip 描述文件（无需 Mac 签名、无 7 天过期限制）。"""
    target = (server_url.strip() or str(request.base_url)).rstrip("/") + "/?source=ios_webclip"
    icon_path = STATIC_DIR / "icons" / "apple-touch-icon.png"
    webclip_payload: dict = {
        "PayloadType": "com.apple.webClip.managed",
        "PayloadVersion": 1,
        "PayloadIdentifier": "com.govagent.app.webclip.payload",
        "PayloadUUID": "7B9A2E41-5C18-4D93-9E12-8F01A6C3D401",
        "PayloadDisplayName": APP_NAME,
        "PayloadDescription": f"在 iOS 主屏幕添加全屏独立运行的“{APP_NAME}”客户端",
        "Label": APP_NAME,
        "URL": target,
        "FullScreen": True,
        "IsRemovable": True,
        "Precomposed": True,
    }
    if icon_path.exists():
        webclip_payload["Icon"] = icon_path.read_bytes()

    profile = {
        "PayloadType": "Configuration",
        "PayloadVersion": 1,
        "PayloadIdentifier": "com.govagent.app.profile",
        "PayloadUUID": "3E8F1C20-9A44-4B71-8D25-1C90B4E7F202",
        "PayloadDisplayName": f"{APP_NAME}（iOS 客户端）",
        "PayloadDescription": "安装后将在 iPhone / iPad 主屏幕生成全屏独立运行的政务智能助手应用图标（连接实验室内网/VPN 大模型服务）。",
        "PayloadOrganization": "GovAgent Lab Research",
        "PayloadRemovalDisallowed": False,
        "PayloadContent": [webclip_payload],
    }
    xml_bytes = plistlib.dumps(profile, fmt=plistlib.FMT_XML)
    return Response(
        content=xml_bytes,
        media_type="application/x-apple-aspen-config",
        headers={"Content-Disposition": 'attachment; filename="GovAgent-iOS.mobileconfig"'},
    )
