"""安全数学计算器与受限子进程 Python 数据分析沙箱。"""
import ast
import json
import math
import operator
import os
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

from ..settings import DATA_DIR, UPLOAD_DIR

# ---------------- 1. 纯 AST 安全数学计算器 ----------------
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_SAFE_FUNCS = {
    "round": round,
    "abs": abs,
    "min": min,
    "max": max,
    "sum": sum,
    "sqrt": math.sqrt,
    "pow": pow,
    "log": math.log,
    "log10": math.log10,
    "ceil": math.ceil,
    "floor": math.floor,
}
_SAFE_CONSTS = {"pi": math.pi, "e": math.e}


def _eval_math_node(node: ast.AST, depth: int = 0):
    if depth > 40:
        raise ValueError("表达式嵌套过深")
    if isinstance(node, ast.Expression):
        return _eval_math_node(node.body, depth + 1)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name) and node.id in _SAFE_CONSTS:
        return _SAFE_CONSTS[node.id]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_eval_math_node(el, depth + 1) for el in node.elts]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_math_node(node.operand, depth + 1))
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_math_node(node.left, depth + 1)
        right = _eval_math_node(node.right, depth + 1)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError("指数过大")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _SAFE_FUNCS:
        args = [_eval_math_node(a, depth + 1) for a in node.args]
        return _SAFE_FUNCS[node.func.id](*args)
    raise ValueError(f"不支持的表达式语法: {type(node).__name__}")


def safe_calculate(expression: str) -> dict:
    expr = expression.strip().replace("×", "*").replace("÷", "/").replace("（", "(").replace("）", ")")
    # 支持百分号简写，如 15% -> (15/100)
    import re
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    tree = ast.parse(expr, mode="eval")
    val = _eval_math_node(tree)
    if isinstance(val, float):
        val = round(val, 6)
    return {"expression": expression, "normalized": expr, "result": val}


# ---------------- 2. 受限子进程 Python 数据分析沙箱 ----------------
ALLOWED_IMPORTS = {
    "math", "statistics", "json", "re", "collections", "itertools", "functools",
    "datetime", "decimal", "fractions", "numpy", "pandas", "sqlite3",
}
FORBIDDEN_ATTRS = {
    "__subclasses__", "__globals__", "__builtins__", "__code__", "__closure__",
    "system", "popen", "spawn", "fork", "execv", "unlink", "remove", "rmdir",
    "to_pickle", "read_pickle",
}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open", "input", "breakpoint", "getattr", "setattr", "delattr"}


def validate_sandbox_ast(code: str) -> str | None:
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"Python 语法错误: {e}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod not in ALLOWED_IMPORTS:
                    return f"沙箱禁止导入模块 `{alias.name}`（允许: {', '.join(sorted(ALLOWED_IMPORTS))}）"
        elif isinstance(node, ast.ImportFrom):
            root_mod = (node.module or "").split(".")[0]
            if root_mod not in ALLOWED_IMPORTS:
                return f"沙箱禁止从 `{node.module}` 导入"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in FORBIDDEN_CALLS:
                return f"沙箱禁止调用内置函数 `{node.func.id}()`，请直接使用预置的 `load_dataset(name)` 或 `query_sql(sql)`"
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_ATTRS or node.attr.startswith("__"):
                return f"沙箱禁止访问属性 `{node.attr}`"
        elif isinstance(node, ast.Name) and node.id.startswith("__"):
            return f"沙箱禁止访问双下划线标识符 `{node.id}`"
    return None


_HARNESS = textwrap.dedent('''
import json, math, statistics, sqlite3, sys
from pathlib import Path
import numpy as np
import pandas as pd

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_FSIZE, (4 * 1024 * 1024, 4 * 1024 * 1024))
except Exception:
    pass

_DS_DIR = Path(sys.argv[1])
_UP_DIR = Path(sys.argv[2])
_DB_PATH = _DS_DIR / "gov_data.db"

def load_dataset(name: str) -> pd.DataFrame:
    """按表名或上传文件ID读取 DataFrame（支持内置政务数据集与用户上传的 csv/xlsx）。"""
    clean = name.strip().replace(".csv", "").replace(".xlsx", "")
    p_csv = _DS_DIR / f"{clean}.csv"
    if p_csv.exists():
        return pd.read_csv(p_csv)
    p_xlsx = _DS_DIR / f"{clean}.xlsx"
    if p_xlsx.exists():
        return pd.read_excel(p_xlsx)
    # 查找上传文件（排除 .meta.json）
    matches = [p for p in _UP_DIR.glob(f"{clean}.*") if p.suffix.lower() in (".csv", ".xlsx", ".xls")]
    if matches:
        p = matches[0]
        if p.suffix.lower() == ".csv":
            return pd.read_csv(p)
        return pd.read_excel(p)
    raise ValueError(f"未找到数据集或表格文件: {name}")

def query_sql(sql: str) -> pd.DataFrame:
    """对内置政务 SQLite 数据库执行只读 SELECT 查询并返回 DataFrame。"""
    s = sql.strip()
    if not s.lower().startswith(("select", "with")):
        raise ValueError("只允许 SELECT / WITH 只读查询")
    uri = f"file:{_DB_PATH.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True, timeout=5) as conn:
        return pd.read_sql_query(s, conn)

pd.set_option("display.max_columns", 20)
pd.set_option("display.max_rows", 60)
pd.set_option("display.width", 200)

# ---- 用户分析代码 ----
''')


def run_python_sandbox(code: str, timeout_s: float = 15.0) -> dict:
    code = textwrap.dedent(code).strip()
    err = validate_sandbox_ast(code)
    if err:
        return {"ok": False, "error": err, "stdout": ""}

    ds_dir = DATA_DIR / "gov_datasets"
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="ga_sbx_") as tmp:
        script_path = Path(tmp) / "analysis.py"
        script_path.write_text(_HARNESS + "\n" + code + "\n", encoding="utf-8")
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
        }
        # Windows 兼容必要环境变量
        for k in ("SYSTEMROOT", "TEMP", "TMP", "HOME"):
            if k in os.environ:
                env[k] = os.environ[k]
        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(script_path), str(ds_dir), str(UPLOAD_DIR)],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"代码执行超时（>{timeout_s}s）", "stdout": "", "time": round(time.perf_counter() - t0, 3)}

    dt = round(time.perf_counter() - t0, 3)
    out = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return {"ok": False, "error": stderr[-800:] or f"退出码 {proc.returncode}", "stdout": out[:2000], "time": dt}
    if not out:
        out = "（代码已执行完毕，但未调用 print() 输出结果；请使用 print() 打印统计结果以便后续分析）"
    return {"ok": True, "stdout": out[:4000], "time": dt}
