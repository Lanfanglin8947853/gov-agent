#!/usr/bin/env python
"""本地 -> 服务器 增量同步工具。

用法:
    python deploy.py            # 同步代码
    python deploy.py --run "bash scripts/status.sh"   # 同步后在服务器执行命令

连接信息从 .deploy.json 读取（已在 .gitignore 中忽略），格式:
    {"host": "192.168.69.236", "user": "lfl", "password": "...", "remote_dir": "/data/home/lfl/gov_agent"}
"""
import argparse
import json
import os
import posixpath
import stat
import sys
from pathlib import Path

import paramiko

ROOT = Path(__file__).resolve().parent
# 需要同步的目录/文件（相对项目根目录）
INCLUDE = ["backend", "scripts", "eval", "docs", "mobile_dist", "requirements.txt", "README.md", "service.sh"]
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", "node_modules", ".git", ".venv"}
EXCLUDE_SUFFIX = {".pyc", ".pyo"}


def load_cfg():
    cfg_file = ROOT / ".deploy.json"
    if not cfg_file.exists():
        sys.exit("缺少 .deploy.json，请参考 deploy.py 顶部说明创建")
    return json.loads(cfg_file.read_text(encoding="utf-8"))


def iter_local_files():
    for item in INCLUDE:
        p = ROOT / item
        if p.is_file():
            yield p
        elif p.is_dir():
            for dirpath, dirnames, filenames in os.walk(p):
                dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
                for fn in filenames:
                    if Path(fn).suffix not in EXCLUDE_SUFFIX:
                        yield Path(dirpath) / fn


def ensure_remote_dir(sftp, path, cache):
    if path in cache:
        return
    parts = path.strip("/").split("/")
    cur = ""
    for part in parts:
        cur += "/" + part
        if cur in cache:
            continue
        try:
            sftp.stat(cur)
        except FileNotFoundError:
            sftp.mkdir(cur)
        cache.add(cur)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", help="同步完成后在服务器项目目录下执行的命令")
    ap.add_argument("--force", action="store_true", help="忽略修改时间，全部上传")
    args = ap.parse_args()

    cfg = load_cfg()
    remote_root = cfg["remote_dir"]
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(cfg["host"], username=cfg["user"], password=cfg["password"], timeout=15)
    sftp = client.open_sftp()

    dir_cache, uploaded, skipped = set(), 0, 0
    for local in iter_local_files():
        rel = local.relative_to(ROOT).as_posix()
        remote = posixpath.join(remote_root, rel)
        ensure_remote_dir(sftp, posixpath.dirname(remote), dir_cache)
        lst = local.stat()
        if not args.force:
            try:
                rst = sftp.stat(remote)
                if int(rst.st_mtime) == int(lst.st_mtime) and (rst.st_size == lst.st_size or rel.endswith(".sh")):
                    skipped += 1
                    continue
            except FileNotFoundError:
                pass
        if rel.endswith(".sh"):
            # Windows 编辑的脚本统一转换为 LF 换行
            data = local.read_bytes().replace(b"\r\n", b"\n")
            with sftp.open(remote, "wb") as fh:
                fh.write(data)
        else:
            sftp.put(str(local), remote)
        sftp.utime(remote, (lst.st_atime, lst.st_mtime))
        if rel.endswith(".sh"):
            sftp.chmod(remote, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP)
        uploaded += 1
    print(f"同步完成：上传 {uploaded} 个文件，跳过 {skipped} 个未变化文件 -> {cfg['host']}:{remote_root}")

    rc = 0
    if args.run:
        import codecs
        _, out, err = client.exec_command(f"cd {remote_root} && {args.run}", timeout=3600)
        dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        ch = out.channel
        while True:
            b = ch.recv(4096)
            if not b:
                break
            sys.stdout.write(dec.decode(b))
            sys.stdout.flush()
        sys.stdout.write(dec.decode(b"", final=True))
        e = err.read().decode(errors="replace")
        if e:
            print(e, end="")
        rc = ch.recv_exit_status()
    sftp.close()
    client.close()
    sys.exit(rc)


if __name__ == "__main__":
    main()
