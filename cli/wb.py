#!/usr/bin/env python3
"""wb：AI Workbench 命令行客户端。

只依赖标准库（urllib），避免为 CLI 引入 httpx 依赖。
环境变量：
    WB_ENDPOINT   默认 http://127.0.0.1:8000
    WB_TOKEN      对应服务端 WORKBENCH_API_TOKEN（X-LAN-Token）
    WB_TENANT     可选，X-Tenant-Id
    WB_USER       可选，X-User-Id（ALLOW_X_USER_ID=true 时用）

用法：wb status / wb ask "…" / wb capture URL / wb import PATH / wb worlds / wb usage
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

ENDPOINT = os.getenv("WB_ENDPOINT", "http://127.0.0.1:8000").rstrip("/")
HEADERS = {"Content-Type": "application/json"}
if os.getenv("WB_TOKEN"):
    HEADERS["X-LAN-Token"] = os.environ["WB_TOKEN"]
if os.getenv("WB_TENANT"):
    HEADERS["X-Tenant-Id"] = os.environ["WB_TENANT"]
if os.getenv("WB_USER"):
    HEADERS["X-User-Id"] = os.environ["WB_USER"]


def _call(method: str, path: str, payload=None):
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    req = urllib.request.Request(ENDPOINT + path, data=data, method=method, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        print(f"HTTP {e.code}: {raw}", file=sys.stderr)
        sys.exit(1)
    except urllib.error.URLError as e:
        print(f"无法连接 {ENDPOINT}：{e.reason}\n先启动服务：python -m app.main", file=sys.stderr)
        sys.exit(1)
    try:
        return json.loads(raw)
    except Exception:
        return raw


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def cmd_status(args):
    _print(_call("GET", "/api/health"))


def cmd_ask(args):
    _print(_call("POST", "/api/ask", {"query": args.query}))


def cmd_capture(args):
    content = args.content
    if args.file:
        with open(args.file, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    _print(_call("POST", "/api/inbox/capture", {
        "url": args.url,
        "title": args.title or args.url,
        "content_md": content or "",
        "client_capture_id": os.urandom(16).hex(),
    }))


def cmd_import(args):
    _print(_call("POST", "/api/files/import", {"path": args.path, "source_type": "cli"}))


def cmd_search(args):
    _print(_call("GET", f"/api/search?q={urllib.parse.quote(args.query)}&limit={args.k}"))


def cmd_scan(args):
    _print(_call("POST", "/api/import/scan", {"root": args.path, "limit": 100}))


def cmd_worlds(args):
    _print(_call("GET", "/api/worlds"))


def cmd_usage(args):
    _print(_call("GET", "/api/usage"))


def main():
    p = argparse.ArgumentParser(prog="wb", description="AI Workbench CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="查看工作台状态")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("ask", help="向工作台提问")
    s.add_argument("query")
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("capture", help="capture 网页/文本")
    s.add_argument("url")
    s.add_argument("--title")
    s.add_argument("--content", help="直接给正文")
    s.add_argument("--file", help="从文件读正文")
    s.set_defaults(func=cmd_capture)

    s = sub.add_parser("import", help="导入本地文件")
    s.add_argument("path")
    s.set_defaults(func=cmd_import)

    s = sub.add_parser("search", help="全文检索")
    s.add_argument("query")
    s.add_argument("--k", type=int, default=8)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("scan", help="扫描本地目录建索引")
    s.add_argument("path")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("worlds", help="列出世界")
    s.set_defaults(func=cmd_worlds)

    s = sub.add_parser("usage", help="查看本租户用量")
    s.set_defaults(func=cmd_usage)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()


