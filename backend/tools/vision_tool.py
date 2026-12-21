"""多模态政务材料识别与合规初审工具（调用本地 Qwen3-VL-4B 视觉模型）。"""
import base64
import json
import mimetypes
from pathlib import Path

from .. import llm
from ..settings import DATA_DIR, UPLOAD_DIR, VISION_FALLBACK

SAMPLE_DIR = DATA_DIR / "gov_samples"


def resolve_image_path(image_id: str) -> Path | None:
    clean = image_id.strip()
    # 1. 内置样例 ID（如 sample_food_permit / food_permit_application.png）
    manifest = SAMPLE_DIR / "manifest.json"
    if manifest.exists():
        for item in json.loads(manifest.read_text(encoding="utf-8")):
            if clean in (item["id"], item["filename"], item["filename"].rsplit(".", 1)[0]):
                p = SAMPLE_DIR / item["filename"]
                if p.exists():
                    return p
    # 2. 用户上传图片 ID
    if clean.isalnum():
        matches = [
            p for p in UPLOAD_DIR.glob(f"{clean}.*")
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")
        ]
        if matches:
            return matches[0]
    return None


async def inspect_material_image(image_id: str, check_focus: str = "提取全部文字字段并核查必填项、有效期与签章完整性") -> dict:
    p = resolve_image_path(image_id)
    if not p:
        return {"ok": False, "error": f"未找到图片附件或样例: {image_id}"}

    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    b64 = base64.b64encode(p.read_bytes()).decode()
    prompt = (
        "你是一名严谨的政务服务窗口材料核验专员。请仔细查看这张政务材料/证照/统计图图片，完成以下核验：\n"
        f"【核验要求】{check_focus}\n"
        "1. 逐项提取图片中出现的所有关键字段名称与对应数值/文字（不得遗漏红字、空白栏、括号提示或图注）；\n"
        "2. 检查是否存在未填写项、过期日期、未签字/未盖章或数据异常，并明确列出每一处具体问题。"
    )
    msgs = [{
        "role": "user",
        "content": [
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            {"type": "text", "text": prompt},
        ],
    }]

    text = ""
    usage = {}
    async for ev in llm.stream_chat(VISION_FALLBACK, msgs, temperature=0.0, max_tokens=1200):
        if ev["type"] == "content":
            text += ev["text"]
        elif ev["type"] == "usage":
            usage = ev
    return {
        "ok": True,
        "image_id": image_id,
        "vision_model": VISION_FALLBACK,
        "extracted_result": text.strip(),
        "usage": usage,
    }
