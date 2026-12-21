"""阶段一（M1）全链路端到端验收脚本：使用 Python 标准库直接从本机请求 http://192.168.69.236:8090。"""
import json
import struct
import urllib.request
import uuid
import zlib

BASE = "http://192.168.69.236:8090"
# 直连内网服务器，绕过本机系统代理
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(method: str, path: str, body: dict | None = None, token: str | None = None):
    headers = {}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    with OPENER.open(req, timeout=180) as resp:
        return json.loads(resp.read().decode("utf-8"))


def make_test_png() -> bytes:
    w, h = 96, 96
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            in_red = 20 <= x < 76 and 20 <= y < 76
            raw.extend((220, 38, 38) if in_red else (255, 255, 255))

    def chunk(tag: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + tag + d + struct.pack(">I", zlib.crc32(tag + d) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def upload_png(token: str, png: bytes) -> dict:
    boundary = f"----GovAgentBoundary{uuid.uuid4().hex}"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="red_box.png"\r\n'
        f"Content-Type: image/png\r\n\r\n"
    ).encode("utf-8") + png + f"\r\n--{boundary}--\r\n".encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}/api/files",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with OPENER.open(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ask_sse(token: str, payload: dict) -> dict:
    meta, sources, verify, usage, content, steps, mode = {}, [], [], {}, "", [], None
    req = urllib.request.Request(
        f"{BASE}/api/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with OPENER.open(req, timeout=180) as resp:
        for raw_ln in resp:
            line = raw_ln.decode("utf-8", errors="ignore").strip()
            if not line.startswith("data:"):
                continue
            ev = json.loads(line[5:].strip())
            t = ev["type"]
            if t == "meta":
                meta = ev
            elif t == "sources":
                sources = ev["sources"]
                steps = ev["steps"]
                mode = ev["mode"]
            elif t == "content":
                content += ev["text"]
            elif t == "verify":
                verify = ev["items"]
            elif t == "done":
                usage = ev["usage"]
            elif t == "error":
                raise RuntimeError(ev["message"])
    return {
        "meta": meta,
        "mode": mode,
        "steps": steps,
        "sources_count": len(sources),
        "top_source": f"《{sources[0]['law']}》{sources[0]['article']}" if sources else None,
        "verify": verify,
        "usage": usage,
        "answer": content.strip(),
    }


def main():
    # 1. 前端首页
    with OPENER.open(f"{BASE}/", timeout=15) as r:
        html = r.read().decode("utf-8")
        assert r.status == 200 and '<meta name="color-scheme"' in html
    print("[1/7] 本机直连前端首页成功 (HTTP 200)")

    # 2. 登录
    auth = http_json("POST", "/api/auth/login", {"username": "admin", "password": "admin123"})
    token = auth["token"]
    print("[2/7] 登录鉴权成功，获取 JWT")

    # 3. 模型与知识库状态
    models = http_json("GET", "/api/models", token=token)
    online = [m["id"] for m in models if m["online"]]
    kb = http_json("GET", "/api/kb/info", token=token)
    print(f"[3/7] 在线模型: {online} | 知识库: {kb['laws']} 部法规 / {kb['articles']} 条")
    assert "qwen3-32b" in online and "qwen3-vl-4b" in online
    assert kb["ready"] and kb["articles"] > 50000

    # 4. 民法典分编合并核验
    civil = http_json("POST", "/api/kb/search", {"query": "《民法典》第一千一百六十五条", "k": 3}, token=token)
    assert civil["mode"] == "exact" and civil["hits"][0]["article"] == "第一千一百六十五条"
    print(f"[4/7] 民法典条号直查通过: {civil['hits'][0]['chapter']} {civil['hits'][0]['article']}")

    # 5. 幻觉对比实验：虚构《行政处罚法》第120条
    fake_q = "《中华人民共和国行政处罚法》第一百二十条规定了什么内容？"
    res_raw = ask_sse(token, {"model": "qwen3-32b", "content": fake_q, "use_kb": False})
    res_rag = ask_sse(token, {"model": "qwen3-32b", "content": fake_q, "use_kb": True})
    print("[5/7] 虚构条号对比测试:")
    print(f"  - 关闭知识库直答: {res_raw['answer'][:150].replace(chr(10), ' ')} | 核验={res_raw['verify']}")
    print(f"  - 开启知识库拒答 (mode={res_rag['mode']}): {res_rag['answer'][:150].replace(chr(10), ' ')}")
    assert res_rag["mode"] == "exact_miss"

    # 6. 混合检索 + 重排序 + 法条核验
    hybrid_q = "行政机关收到政府信息公开申请后，不能当场答复的，应当在多少个工作日内予以答复？"
    res_hyb = ask_sse(token, {"model": "qwen3-32b", "content": hybrid_q, "use_kb": True})
    print(f"[6/7] 混合检索问答: top_source={res_hyb['top_source']} | 耗时={res_hyb['usage']}")
    print(f"  - 回答摘要: {res_hyb['answer'][:150].replace(chr(10), ' ')}")
    print(f"  - 法条核验: {res_hyb['verify']}")

    # 7. 多模态看图自动路由
    up = upload_png(token, make_test_png())
    res_vis = ask_sse(
        token,
        {
            "model": "qwen3-32b",
            "content": "请一句话描述这张图片里的图形和颜色。",
            "images": [up["id"]],
            "use_kb": False,
        },
    )
    print(
        f"[7/7] 多模态自动路由看图: model={res_vis['meta']['model']} "
        f"({res_vis['meta']['route_reason']}) -> {res_vis['answer']}"
    )
    assert res_vis["meta"]["model"] == "qwen3-vl-4b"

    # 清理本次自动化验收创建的临时会话，保持用户登录后的会话列表干净
    for r_item in (res_raw, res_rag, res_hyb, res_vis):
        cid = r_item["meta"].get("chat_id")
        if cid:
            http_json("DELETE", f"/api/chats/{cid}", token=token)
    print("[清理] 已清理自动化测试临时会话")


if __name__ == "__main__":
    main()
