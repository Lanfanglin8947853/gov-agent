"""政务数据集目录与只读 SQL / 表格探查工具。"""
import json
import sqlite3
from pathlib import Path

import pandas as pd

from ..settings import DATA_DIR, UPLOAD_DIR

DS_DIR = DATA_DIR / "gov_datasets"
DB_FILE = DS_DIR / "gov_data.db"


def list_available_datasets(uploaded_files: list[str] | None = None) -> dict:
    """列出所有可分析的内置政务统计数据集及当前会话上传的 Excel/CSV 表格。"""
    items = []
    manifest = DS_DIR / "manifest.json"
    if manifest.exists():
        items.extend(json.loads(manifest.read_text(encoding="utf-8")))

    uploaded_info = []
    for fid in uploaded_files or []:
        matches = [p for p in UPLOAD_DIR.glob(f"{fid}.*") if p.suffix.lower() in (".csv", ".xlsx", ".xls")]
        if not matches:
            continue
        p = matches[0]
        try:
            df = pd.read_csv(p, nrows=5) if p.suffix.lower() == ".csv" else pd.read_excel(p, nrows=5)
            total_rows = (
                sum(1 for _ in p.open(encoding="utf-8", errors="ignore")) - 1
                if p.suffix.lower() == ".csv"
                else len(pd.read_excel(p))
            )
            meta_file = UPLOAD_DIR / f"{fid}.meta.json"
            orig_name = json.loads(meta_file.read_text(encoding="utf-8")).get("name", p.name) if meta_file.exists() else p.name
            uploaded_info.append({
                "file_id": fid,
                "original_name": orig_name,
                "rows": total_rows,
                "columns": list(df.columns),
                "sample_rows": df.head(3).to_dict(orient="records"),
                "usage_hint": f"在 python_analysis 中调用 load_dataset('{fid}') 即可读取完整表格。",
            })
        except Exception as e:
            uploaded_info.append({"file_id": fid, "error": str(e)})

    return {"builtin_datasets": items, "uploaded_tables": uploaded_info}


def query_gov_sql(sql: str, limit: int = 80) -> dict:
    """对内置政务 SQLite 数据库（gov_data.db）执行只读 SELECT 查询。"""
    s = sql.strip().rstrip(";")
    low = s.lower()
    if not low.startswith(("select", "with")):
        return {"ok": False, "error": "仅允许执行 SELECT 或 WITH 开头的只读查询语句。"}
    for kw in ("insert ", "update ", "delete ", "drop ", "alter ", "attach ", "pragma ", "create "):
        if kw in low:
            return {"ok": False, "error": f"检测到禁止的 SQL 关键字: {kw.strip()}"}
    if not DB_FILE.exists():
        return {"ok": False, "error": "政务统计数据库尚未初始化，请先运行 scripts/init_stage3_assets.py"}

    uri = f"file:{DB_FILE.as_posix()}?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=5) as conn:
            cur = conn.execute(s)
            cols = [d[0] for d in (cur.description or [])]
            rows = cur.fetchmany(limit)
            out = {
                "ok": True,
                "columns": cols,
                "row_count": len(rows),
                "truncated": len(rows) == limit,
                "rows": [list(r) for r in rows],
            }
            if not rows:
                out["warning"] = "查询返回 0 行（注意 month 字段格式为 '2026-01'~'2026-12'）！请检查 WHERE 条件或改用 SELECT * 查看实际值，严禁在无返回行时假定数值。"
            return out
    except Exception as e:
        return {"ok": False, "error": f"SQL 执行错误: {e}"}
