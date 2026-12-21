"""对话接口：SSE 流式输出，统一接入阶段四多模型路由、失败自动升级、LangGraph 状态图编排与双维计费审计。"""
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import db
from ..auth import current_user
from ..router.executor import execute_routed_turn
from ..settings import DEFAULT_MODEL, MODELS, UPLOAD_DIR

router = APIRouter(prefix="/api/chat", tags=["chat"])

HISTORY_TURNS = 6


class ChatRequest(BaseModel):
    chat_id: str | None = None
    model: str | None = "auto"  # "auto" 表示启用自动路由；也可指定具体模型 id
    route_strategy: str = "cascade"  # cascade | rule | llm_router | always_large | always_small
    use_langgraph: bool = True       # 复杂多步任务是否启用 LangGraph 状态图编排
    content: str = Field(..., min_length=1, max_length=8000)
    images: list[str] = Field(default_factory=list, max_length=4)
    files: list[str] = Field(default_factory=list, max_length=4)
    use_kb: bool = True
    agent_mode: bool = True
    thinking: bool = False
    top_k: int = Field(6, ge=1, le=12)


def _sse(obj: dict) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


def _resolve_file_badges(file_ids: list[str]) -> list[dict]:
    badges = []
    for fid in file_ids:
        meta_p = UPLOAD_DIR / f"{fid}.meta.json"
        name = fid
        if meta_p.exists():
            try:
                name = json.loads(meta_p.read_text(encoding="utf-8")).get("name", fid)
            except Exception:
                pass
        badges.append({"id": fid, "name": name})
    return badges


@router.post("/completions")
async def completions(req: ChatRequest, user=Depends(current_user)):
    file_badges = _resolve_file_badges(req.files)
    with db.conn() as c:
        if req.chat_id:
            chat = c.execute("SELECT * FROM chats WHERE id=? AND user_id=?", (req.chat_id, user["id"])).fetchone()
            if not chat:
                raise HTTPException(404, "会话不存在")
            chat_id = req.chat_id
        else:
            chat_id = db.new_id()
            c.execute(
                "INSERT INTO chats VALUES (?,?,?,?,?)",
                (chat_id, user["id"], req.content.strip()[:30], db.now(), db.now()),
            )
        history = c.execute(
            "SELECT role, content FROM messages WHERE chat_id=? ORDER BY created_at DESC LIMIT ?",
            (chat_id, HISTORY_TURNS * 2),
        ).fetchall()[::-1]
        user_msg_id = db.new_id()
        user_meta = {"images": req.images, "files": file_badges}
        c.execute(
            "INSERT INTO messages VALUES (?,?,?,?,?,?)",
            (user_msg_id, chat_id, "user", req.content, json.dumps(user_meta, ensure_ascii=False), db.now()),
        )

    asst_id = db.new_id()
    hist_dicts = [{"role": r["role"], "content": r["content"]} for r in history]

    async def gen():
        model_id = DEFAULT_MODEL
        initial_model = DEFAULT_MODEL
        route_reason = ""
        strategy = req.route_strategy
        orchestration = "direct_rag"
        difficulty = "easy"
        intent = "law_qa"
        escalated = False
        escalation_reason = ""

        meta: dict = {
            "model": model_id,
            "model_name": MODELS[model_id]["name"],
            "route_reason": "",
            "strategy": strategy,
            "initial_model": initial_model,
            "escalated": False,
            "escalation_reason": "",
            "orchestration": orchestration,
            "difficulty": difficulty,
            "intent": intent,
            "use_kb": req.use_kb,
            "agent_mode": req.agent_mode,
            "agent_steps": [],
            "reports": [],
            "sources": [],
            "verify": [],
            "steps": [],
        }
        content, reasoning, usage, status, err = "", "", {}, "ok", None

        try:
            async for ev in execute_routed_turn(
                user_content=req.content,
                history=hist_dicts,
                images=req.images,
                files=req.files,
                use_kb=req.use_kb,
                agent_mode=req.agent_mode,
                requested_model=req.model,
                strategy=req.route_strategy,
                enable_langgraph=req.use_langgraph,
                thinking=req.thinking,
                top_k=req.top_k,
            ):
                etype = ev["type"]
                if etype == "route_decision":
                    model_id = ev["model"]
                    initial_model = ev["initial_model"]
                    route_reason = ev["route_reason"]
                    strategy = ev["strategy"]
                    orchestration = ev["orchestration"]
                    difficulty = ev["difficulty"]
                    intent = ev["intent"]
                    meta.update({
                        "model": model_id,
                        "model_name": ev["model_name"],
                        "initial_model": initial_model,
                        "route_reason": route_reason,
                        "strategy": strategy,
                        "orchestration": orchestration,
                        "difficulty": difficulty,
                        "intent": intent,
                        "agent_mode": orchestration != "direct_rag",
                    })
                    yield _sse({
                        "type": "meta",
                        "chat_id": chat_id,
                        "user_message_id": user_msg_id,
                        "message_id": asst_id,
                        "model": model_id,
                        "model_name": ev["model_name"],
                        "initial_model": initial_model,
                        "route_reason": route_reason,
                        "strategy": strategy,
                        "orchestration": orchestration,
                        "difficulty": difficulty,
                        "intent": intent,
                        "agent_mode": orchestration != "direct_rag",
                    })
                elif etype == "escalation":
                    escalated = True
                    escalation_reason = ev["reason"]
                    model_id = ev["to_model"]
                    orchestration = ev["orchestration"]
                    content = ""
                    reasoning = ""
                    meta["reports"] = []
                    meta["verify"] = []
                    meta["model"] = model_id
                    meta["model_name"] = ev["to_model_name"]
                    meta["escalated"] = True
                    meta["escalation_reason"] = escalation_reason
                    meta["orchestration"] = orchestration
                    meta["route_reason"] = f"质量门控升级：{ev['from_model_name']} → {ev['to_model_name']}（{escalation_reason}）"
                    yield _sse(ev)
                elif etype == "status":
                    yield _sse(ev)
                elif etype == "agent_step":
                    if ev.get("phase") == "end":
                        meta["agent_steps"].append({
                            k: ev[k]
                            for k in ("step", "tool", "label", "args", "ok", "time", "summary", "output")
                            if k in ev
                        })
                    yield _sse(ev)
                elif etype == "sources":
                    meta["sources"] = ev["sources"]
                    meta["steps"] = ev.get("steps", [])
                    meta["retrieval_mode"] = ev.get("mode", "hybrid")
                    meta["retrieval_time"] = ev.get("time")
                    yield _sse(ev)
                elif etype == "report":
                    meta["reports"].append(ev["report"])
                    yield _sse(ev)
                elif etype == "reasoning":
                    reasoning += ev["text"]
                    yield _sse(ev)
                elif etype == "content":
                    content += ev["text"]
                    yield _sse(ev)
                elif etype == "verify":
                    meta["verify"] = ev["items"]
                    yield _sse(ev)
                elif etype == "usage":
                    usage = {k: v for k, v in ev.items() if k != "type"}

        except Exception as e:
            status, err = "error", str(e)
            msg = f"调用模型失败：{e}"
            if "ConnectError" in type(e).__name__ or "connect" in str(e).lower():
                msg = f"{MODELS.get(model_id, {}).get('name', model_id)} 当前离线（模型服务未启动或 GPU 被占用）。"
            content = content or msg
            yield _sse({"type": "error", "message": msg})

        meta["usage"] = usage
        if reasoning:
            meta["reasoning"] = reasoning
        scenario = intent or ("law" if req.use_kb else "general")

        with db.conn() as c:
            c.execute(
                "INSERT INTO messages VALUES (?,?,?,?,?,?)",
                (asst_id, chat_id, "assistant", content, json.dumps(meta, ensure_ascii=False), db.now()),
            )
            c.execute("UPDATE chats SET updated_at=? WHERE id=?", (db.now(), chat_id))
            c.execute(
                """INSERT INTO call_logs(
                       user_id, chat_id, message_id, model_id, route_reason, scenario,
                       use_kb, has_image, prompt_tokens, completion_tokens, ttft, total_time, cost,
                       status, error, created_at,
                       strategy, initial_model, escalated, escalation_reason,
                       orchestration, difficulty, gpu_cost, router_cost
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    user["id"],
                    chat_id,
                    asst_id,
                    model_id,
                    meta["route_reason"],
                    scenario,
                    int(req.use_kb),
                    int(bool(req.images)),
                    usage.get("prompt_tokens"),
                    usage.get("completion_tokens"),
                    usage.get("ttft"),
                    usage.get("total_time"),
                    usage.get("cost"),
                    status,
                    err,
                    db.now(),
                    strategy,
                    initial_model,
                    int(escalated),
                    escalation_reason,
                    orchestration,
                    difficulty,
                    usage.get("gpu_cost", 0.0),
                    usage.get("router_cost", 0.0),
                ),
            )
        yield _sse({"type": "done", "usage": usage, "message_id": asst_id})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
