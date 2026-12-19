"""AI 文件整理（P7-2）：先出建议清单，用户勾选后才落地；每步可回溯。

判定不依赖外部大模型，而是可解释的规则引擎——每条建议都带 `reason` 与 `confidence`，
因为整理动作会改用户的资料，必须能说清"为什么这么动"。规则分层：

| 类型 | 触发条件 | 动作 | 风险 |
|---|---|---|---|
| `duplicate_content` | 多个活跃文件共享同一 blob_sha256 | 保留最新，其余软删 + 打 `dup_of:<id>` 标签 | 中（软删可恢复） |
| `orphan` | 文件不属于任何世界 | 归档进租户默认图书馆 | 低 |
| `untidy_title` | 标题含"副本/最终/新建/未命名"、多余空格、或丢失扩展名 | 规范化标题 | 低 |
| `missing_mime` | `mime` 为空或是 `application/octet-stream` | 按扩展名补 MIME | 低 |
| `untagged` | 无标签且标题/正文能推断出类别 | 打 1–2 个标签 | 低 |
| `stale_draft` | 超过 90 天未更新且不在任何世界 | 打 `待归档` 标签 | 低 |

所有动作都是幂等或可逆的：软删走 `deleted_at`，标签可移除，标题/MIME 可改回。
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
from datetime import datetime, timedelta, timezone

# 标题里常见的"脏词"：出现即视为需要规范化
DIRTY_PATTERNS = [
    (r"\s*[-_—]*\s*副本(\s*\(\d+\))?", ""),
    (r"\s*\(\d+\)\s*(?=\.[^.]+$|$)", ""),
    (r"(?i)\b(final|copy|new|untitled|未命名|新建|最终版?|最新)\b\s*", ""),
    (r"[ \t]{2,}", " "),
]

# 标题关键词 → 标签（中文业务语境，宁少勿滥）
TAG_RULES = [
    (("合规", "CE", "EN71", "ASTM", "CPSIA", "SABER", "认证"), ["合规"]),
    (("报价", "价格", "成本", "quote"), ["报价"]),
    (("会议", "纪要", "minutes"), ["会议纪要"]),
    (("接口", "API", "schema", "规格", "spec"), ["技术文档"]),
    (("合同", "协议", "contract"), ["合同"]),
    (("台账", "清单", "list", "checklist"), ["台账"]),
    (("设计", "图纸", "drawing", "BOM"), ["设计"]),
]

STALE_DAYS = 90

# Windows 上 mimetypes 会把 .csv 猜成 application/vnd.ms-excel（注册表来源），
# 统一钉死成 IANA 类型，避免同一份文件在不同机器上拿到不同 MIME。
_MIME_BY_EXT = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".md": "text/markdown",
    ".json": "application/json",
    ".yaml": "application/x-yaml",
    ".yml": "application/x-yaml",
    ".txt": "text/plain",
    ".log": "text/plain",
}


def _now():
    return datetime.now(timezone.utc)


def _norm_title(title: str) -> str:
    out = title or ""
    for pat, rep in DIRTY_PATTERNS:
        out = re.sub(pat, rep, out)
    out = out.strip().strip("-_ ")
    base, ext = os.path.splitext(out)
    base = base.strip()
    return (base + ext) if base else (title or "")


def _guess_tags(title: str, preview: str = "") -> list[str]:
    hay = f"{title} {preview[:500]}"
    tags = []
    for keys, names in TAG_RULES:
        if any(k.lower() in hay.lower() for k in keys):
            tags.extend(names)
    return sorted(set(tags))[:2]


def _active_files(conn, tenant_id: str):
    rows = conn.execute(
        """SELECT f.id, f.title, f.mime, f.source_type, f.created_at, f.tenant_id,
                  v.blob_sha256, v.size
             FROM files f LEFT JOIN file_versions v ON v.id = f.current_version_id
            WHERE f.deleted_at IS NULL AND COALESCE(f.tenant_id,'default')=?
            ORDER BY f.id DESC""", (tenant_id or "default",)).fetchall()
    return [dict(r) for r in rows]


def analyze(conn, tenant_id: str = "default", limit: int = 400) -> dict:
    files = _active_files(conn, tenant_id)[:limit]
    issues: list[dict] = []

    # 1) 重复内容：同一 sha256 多份
    by_sha: dict[str, list[dict]] = {}
    for f in files:
        if f.get("blob_sha256"):
            by_sha.setdefault(f["blob_sha256"], []).append(f)
    for sha, group in by_sha.items():
        if len(group) < 2:
            continue
        keep = max(group, key=lambda x: (x["id"], x["created_at"] or ""))
        dups = [g for g in group if g["id"] != keep["id"]]
        issues.append({
            "kind": "duplicate_content",
            "severity": "medium",
            "file_ids": [g["id"] for g in dups],
            "keep_file_id": keep["id"],
            "titles": [g["title"] for g in group],
            "reason": f"{len(group)} 个文件内容完全相同（sha256 {sha[:12]}…），保留 #{keep['id']}",
            "confidence": 0.99,
            "action": {"type": "dedupe", "keep_file_id": keep["id"],
                       "trash_file_ids": [g["id"] for g in dups]},
        })

    world_membership = _world_membership(conn, tenant_id)
    default_world = _default_world(conn, tenant_id)

    for f in files:
        if f["id"] in world_membership:
            continue
        if default_world:
            issues.append({
                "kind": "orphan", "severity": "low", "file_ids": [f["id"]],
                "titles": [f["title"]],
                "reason": "文件不属于任何世界，检索与协作时看不到",
                "confidence": 0.9,
                "action": {"type": "add_to_world", "world_id": default_world, "file_ids": [f["id"]]},
            })

    for f in files:
        new_title = _norm_title(f["title"])
        if new_title and new_title != f["title"]:
            issues.append({
                "kind": "untidy_title", "severity": "low", "file_ids": [f["id"]],
                "titles": [f["title"]],
                "reason": f"标题含冗余词，规范化为「{new_title}」",
                "confidence": 0.8,
                "action": {"type": "rename", "file_id": f["id"], "title": new_title},
            })

    for f in files:
        mime = (f.get("mime") or "").strip()
        ext = os.path.splitext(f["title"] or "")[1].lower()
        if mime in ("", "application/octet-stream") and ext:
            guess = _MIME_BY_EXT.get(ext) or mimetypes.guess_type("x" + ext)[0]
            if guess:
                issues.append({
                    "kind": "missing_mime", "severity": "low", "file_ids": [f["id"]],
                    "titles": [f["title"]],
                    "reason": f"MIME 缺失/笼统，按扩展名 {ext} 推断为 {guess}（影响预览与检索）",
                    "confidence": 0.85,
                    "action": {"type": "fix_mime", "file_id": f["id"], "mime": guess},
                })

    tagged = _tagged_ids(conn)
    for f in files:
        if f["id"] in tagged:
            continue
        tags = _guess_tags(f["title"] or "", _preview(conn, f["id"]))
        if tags:
            issues.append({
                "kind": "untagged", "severity": "low", "file_ids": [f["id"]],
                "titles": [f["title"]],
                "reason": f"无标签，按标题/正文推断属于「{'、'.join(tags)}」",
                "confidence": 0.7,
                "action": {"type": "tag", "file_id": f["id"], "tags": tags},
            })

    cutoff = (_now() - timedelta(days=STALE_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    for f in files:
        if (f.get("created_at") or "") < cutoff and f["id"] not in world_membership:
            issues.append({
                "kind": "stale_draft", "severity": "low", "file_ids": [f["id"]],
                "titles": [f["title"]],
                "reason": f"创建超过 {STALE_DAYS} 天且不属于任何世界，建议打「待归档」标签",
                "confidence": 0.6,
                "action": {"type": "tag", "file_id": f["id"], "tags": ["待归档"]},
            })

    for i, it in enumerate(issues, start=1):
        it["id"] = f"iss_{i}"
    return {
        "tenant_id": tenant_id or "default",
        "scanned": len(files),
        "issues": issues,
        "counts": _counts(issues),
        "default_world": default_world,
    }


def _counts(issues):
    out: dict[str, int] = {}
    for it in issues:
        out[it["kind"]] = out.get(it["kind"], 0) + 1
    return out


def _preview(conn, file_id: int, limit: int = 400) -> str:
    r = conn.execute(
        "SELECT chunk_text FROM chunks WHERE file_id=? ORDER BY chunk_index LIMIT 1", (file_id,)).fetchone()
    return (r["chunk_text"] or "")[:limit] if r else ""


def _tagged_ids(conn) -> set[int]:
    try:
        return {r["file_id"] for r in conn.execute("SELECT DISTINCT file_id FROM file_tags").fetchall()}
    except Exception:
        return set()


def _world_membership(conn, tenant_id: str) -> set[int]:
    rows = conn.execute(
        """SELECT DISTINCT r.file_id FROM world_file_refs r
             JOIN worlds w ON w.world_id = r.world_id
            WHERE COALESCE(w.tenant_id,'default')=?""", (tenant_id or "default",)).fetchall()
    return {r["file_id"] for r in rows}


def _default_world(conn, tenant_id: str) -> str | None:
    row = conn.execute(
        "SELECT world_id FROM worlds WHERE COALESCE(tenant_id,'default')=? "
        "ORDER BY CASE WHEN is_default_library=1 THEN 0 ELSE 1 END, rowid LIMIT 1",
        (tenant_id or "default",)).fetchone() if _has_col(conn, "worlds", "is_default_library") else \
        conn.execute("SELECT world_id FROM worlds WHERE COALESCE(tenant_id,'default')=? "
                     "ORDER BY rowid LIMIT 1", (tenant_id or "default",)).fetchone()
    return row["world_id"] if row else None


def _has_col(conn, table: str, col: str) -> bool:
    try:
        return any(r[1] == col for r in conn.execute(f"PRAGMA table_info({table})"))
    except Exception:
        return False


# ---------------------------------------------------------------- apply

def apply(conn, tenant_id: str, decisions: list[dict], dry_run: bool = False) -> dict:
    """按决策执行。`decisions` 形如 [{action:{type, ...}}] 或直接 [{type: ...}]。"""
    results = []
    applied = 0
    for d in decisions:
        act = d.get("action") or d
        t = act.get("type")
        try:
            if t == "dedupe":
                keep = int(act["keep_file_id"])
                ids = [int(x) for x in act.get("trash_file_ids") or []]
                if not dry_run:
                    for fid in ids:
                        conn.execute("UPDATE files SET deleted_at=datetime('now') WHERE id=?", (fid,))
                        _add_tag(conn, fid, f"dup_of:{keep}")
                results.append({"type": t, "ok": True, "trashed": ids, "kept": keep})
                applied += 1
            elif t == "add_to_world":
                wid = act["world_id"]
                ids = [int(x) for x in act.get("file_ids") or []]
                if not dry_run:
                    for fid in ids:
                        conn.execute(
                            "INSERT OR IGNORE INTO world_file_refs(world_id, file_id, note) "
                            "VALUES (?,?, 'AI 整理归档')", (wid, fid))
                _emit(conn, wid, "ai_organize", {"action": "add_to_world", "files": ids}, tenant_id)
                results.append({"type": t, "ok": True, "world_id": wid, "files": ids})
                applied += 1
            elif t == "rename":
                fid, title = int(act["file_id"]), act["title"]
                if not dry_run:
                    conn.execute("UPDATE files SET title=? WHERE id=?", (title, fid))
                results.append({"type": t, "ok": True, "file_id": fid, "title": title})
                applied += 1
            elif t == "fix_mime":
                fid, mime = int(act["file_id"]), act["mime"]
                if not dry_run:
                    conn.execute("UPDATE files SET mime=? WHERE id=?", (mime, fid))
                results.append({"type": t, "ok": True, "file_id": fid, "mime": mime})
                applied += 1
            elif t == "tag":
                fid = int(act["file_id"])
                tags = act.get("tags") or []
                if not dry_run:
                    for tag in tags:
                        _add_tag(conn, fid, tag)
                results.append({"type": t, "ok": True, "file_id": fid, "tags": tags})
                applied += 1
            else:
                results.append({"type": t, "ok": False, "error": "unknown_action"})
        except Exception as exc:
            results.append({"type": t, "ok": False, "error": str(exc)})

    if not dry_run:
        conn.execute(
            "INSERT INTO ai_organize_runs(tenant_id, mode, dry_run, issues, applied, summary_json) "
            "VALUES (?, 'apply', ?, ?, ?, ?)",
            (tenant_id or "", 1 if dry_run else 0, len(decisions), applied,
             json.dumps(results, ensure_ascii=False)))
        conn.commit()
    return {"dry_run": dry_run, "requested": len(decisions), "applied": applied, "results": results}


def _add_tag(conn, file_id: int, name: str) -> None:
    r = conn.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
    tag_id = r["id"] if r else conn.execute("INSERT INTO tags(name) VALUES (?)", (name,)).lastrowid
    conn.execute("INSERT OR IGNORE INTO file_tags(file_id, tag_id) VALUES (?,?)", (file_id, tag_id))


def _emit(conn, world_id: str, event_type: str, payload: dict, tenant_id: str) -> None:
    try:
        from app.ledger import append_event
        append_event(conn, world_id, event_type, payload, actor="ai")
    except Exception:
        pass
