"""AI 副驾的 HTTP 面（R23 / R24）：会话、消息、技能目录、本机模型状态、流式回合。"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Response, UploadFile, File, Form
from fastapi.responses import StreamingResponse

from app import ai_copilot, ai_local
from app.db import get_conn

router = APIRouter(prefix="/api/ai", tags=["ai-copilot"])


def _require_session(sid: int):
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "session_not_found")


@router.get("/runtime")
def runtime():
    """本机模型状态：有没有权重、跑没跑起来、调过几次。页面右上角就显示这个。"""
    return ai_local.status()


@router.get("/models")
def models():
    """本机有哪些权重、哪个在用、哪个是视觉专用（不能当对话模型）。"""
    return {"models": ai_local.list_models(), "current": (ai_local.pick_model() or {}).get("name")}


@router.post("/models/use")
def use_model(body: dict):
    try:
        return ai_local.use_model((body or {}).get("name", ""))
    except KeyError:
        raise HTTPException(404, "model_not_found")


@router.get("/skills")
def skills():
    return {"count": len(ai_copilot.SKILLS), "skills": ai_copilot.skills_catalog()}


@router.get("/param-spec")
def param_spec(tool: str = ""):
    """R182 参数规格审计：声明串驱动后，新技能漏登记只会差个中文标签，不会再漏掉表单。"""
    if tool:
        return {"tool": tool, "spec": ai_copilot.param_spec(tool)}
    return ai_copilot.spec_audit()


@router.get("/recent-files")
def recent_files(limit: int = 10, q: str = "", want: str = ""):
    """表单「路径」字段的候选：最近附件 + 文件库原件 + 工作区顶层文件（只列真实存在的）。

    want=text 只给文本文件（file.read / code.edit），want=doc 只给 PDF/docx/图片（doc.read / image.see）。
    """
    return {"files": ai_copilot.recent_paths(limit=limit, q=q, want=want)}


@router.get("/browse")
def browse(dir: str = "", q: str = "", want: str = "", limit: int = 200, offset: int = 0,
           mode: str = ""):
    """R183 路径浏览器：dir 为空=「最近」，给目录=翻目录（合法性由 fs_edit 的授权根把关）。
    R186：mode=content 时按内容检索（chunks_fts），忽略 dir。"""
    try:
        return ai_copilot.browse_paths(dir_path=dir, q=q, want=want, limit=limit, offset=offset,
                                       mode=mode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        from app.fs_edit import FsError
        if isinstance(e, FsError):
            raise HTTPException(400, f"{e.code}: {e.message}")
        raise HTTPException(500, f"{type(e).__name__}: {e}")


@router.get("/corpus")
def corpus():
    """R188：库里有多少可检索的文字——给「搜不到」一个可核对的数字。"""
    return ai_copilot.corpus_stats()


@router.post("/corpus/seed")
def corpus_seed(body: dict | None = None):
    """R188：一键把工作区文档导进文件库（幂等）。搜索空白的根因多半在这里。"""
    b = body or {}
    return ai_copilot.seed_corpus(max_files=int(b.get("max_files") or 200),
                                  max_bytes=int(b.get("max_bytes") or 1536 * 1024),
                                  dirs=b.get("dirs") or None)


@router.post("/sessions")
def create_session(body: dict | None = None):
    return ai_copilot.create_session((body or {}).get("title", ""),
                                     (body or {}).get("model", "") or "")


@router.patch("/sessions/{sid}/model")
def set_session_model(sid: int, body: dict):
    """R51 会话级模型：只换这条会话用的权重，别的会话不受影响；传空串 = 跟随全局默认。"""
    try:
        return ai_copilot.set_session_model(sid, (body or {}).get("model", "") or "")
    except KeyError as e:
        code = str(e).strip("'\"")
        raise HTTPException(404 if code == "session_not_found" else 404, code)


@router.get("/sessions")
def list_sessions(limit: int = 30, q: str = ""):
    return {"sessions": ai_copilot.search_sessions(q, limit)}


@router.patch("/sessions/{sid}")
def rename_session(sid: int, body: dict):
    """改标题。侧栏里能改名字，对话才像资产而不是流水。"""
    try:
        return ai_copilot.rename_session(sid, (body or {}).get("title", ""))
    except ValueError:
        raise HTTPException(400, "title_required")
    except KeyError:
        raise HTTPException(404, "session_not_found")


@router.patch("/sessions/{sid}/pin")
def pin_session(sid: int, body: dict | None = None):
    """置顶：常看的那条会话不该被新对话挤下去。"""
    try:
        return ai_copilot.pin_session(sid, bool((body or {}).get("pinned", True)))
    except KeyError:
        raise HTTPException(404, "session_not_found")


@router.post("/sessions/{sid}/truncate")
def truncate_session(sid: int, body: dict):
    """编辑某句提问后重发：把这条之后的内容删掉。"""
    mid = int((body or {}).get("after_id") or 0)
    if mid <= 0:
        raise HTTPException(400, "after_id_required")
    _require_session(sid)
    return ai_copilot.truncate_after(sid, mid)


@router.post("/messages/{mid}/feedback")
def message_feedback(mid: int, body: dict):
    """👍 / 👎 / 取消（1 / -1 / 0）。答得好不好要能回流，不能只靠缺口清单。"""
    try:
        return ai_copilot.set_feedback(mid, int((body or {}).get("score", 0)),
                                      learn=bool((body or {}).get("learn", True)))
    except ValueError:
        raise HTTPException(400, "bad_score")
    except KeyError:
        raise HTTPException(404, "message_not_found")


@router.post("/upload")
async def upload(session_id: int = Form(0), file: UploadFile = File(...)):
    """附件：存到 ~/.ai-workbench/ai_uploads/<会话>/，回路径，副驾用 file.read 就能读。"""
    data = await file.read()
    try:
        return ai_copilot.save_upload(session_id, file.filename or "file", data)
    except ValueError as e:
        raise HTTPException(413 if str(e) == "too_large" else 400, str(e))


@router.delete("/sessions/{sid}")
def delete_session(sid: int):
    try:
        return ai_copilot.delete_session(sid)
    except KeyError:
        raise HTTPException(404, "session_not_found")


@router.get("/sessions/{sid}")
def session_detail(sid: int):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "session_not_found")
    return {"session": dict(row), "messages": ai_copilot.history(sid, limit=100),
            "actions": ai_copilot.actions(sid, limit=50),
            "usage": ai_copilot.session_usage(sid),
            "model_state": ai_local.model_state(((row["model"] or "") if row else "").strip())}


@router.get("/sessions/{sid}/usage")
def session_usage(sid: int):
    """R63：只算用量，不搬消息——每轮生成完都要刷一次，别为了一根细条拉 100 条记录。"""
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM ai_sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "session_not_found")
    return ai_copilot.session_usage(sid)


@router.get("/sessions/{sid}/export")
def export_session(sid: int, fmt: str = "md"):
    """R63：会话导出。fmt=md 给交付/存档，fmt=json 给复盘与二次处理。"""
    if fmt not in ("md", "json"):
        raise HTTPException(400, "bad_fmt")
    try:
        text, media, name = ai_copilot.export_session(sid, fmt)
    except KeyError:
        raise HTTPException(404, "session_not_found")
    from urllib.parse import quote
    return Response(content=text, media_type=media,
                    headers={"Content-Disposition":
                             f"attachment; filename=\"session-{sid}.{fmt}\"; "
                             f"filename*=UTF-8''{quote(name)}"})


@router.post("/sessions/{sid}/messages")
def send_message(sid: int, body: dict):
    """一轮对话：body = {text, deep?, confirm?}。写库动作默认**不执行**，先返回 needs_confirm。"""
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "text_required")
    _require_session(sid)
    user = ai_copilot.add_user_message(sid, text)
    reply = ai_copilot.respond(sid, text, deep=bool(body.get("deep")),
                              confirm=bool(body.get("confirm")))
    return {"user": user, "reply": reply}


@router.post("/sessions/{sid}/stream")
def stream_message(sid: int, body: dict):
    """流式回合（SSE）：plan / tool / delta / pending / done 五种事件，页面边跑边画。"""
    text = (body.get("text") or "").strip()
    deep = bool(body.get("deep"))
    confirm = bool(body.get("confirm"))
    regen = bool(body.get("regen"))
    web = bool(body.get("web"))          # R195：输入框「联网」开关
    # R180：反问候选被点中 → 直接按用户选的技能执行，不再重新猜意图
    force = [c for c in (body.get("force") or []) if isinstance(c, dict) and c.get("tool")] or None
    _require_session(sid)
    if regen and not text:
        # 重新生成：沿用上一条用户消息，不重复入库，也不把旧答案留在历史里
        last_user = [m for m in ai_copilot.history(sid, limit=8) if m["role"] == "user"]
        if not last_user:
            raise HTTPException(400, "text_required")
        text = last_user[-1]["content"]
        ai_copilot.drop_last_assistant(sid)
    elif text:
        ai_copilot.add_user_message(sid, text)
    elif confirm or force:
        # 「确认执行」是一次新的 POST，但没有新话要说：沿用该会话最后一条用户消息重新规划
        last_user = [m for m in ai_copilot.history(sid, limit=6) if m["role"] == "user"]
        if not last_user:
            raise HTTPException(400, "text_required")
        text = last_user[-1]["content"]
    else:
        raise HTTPException(400, "text_required")

    def gen():
        try:
            for ev in ai_copilot.respond_events(sid, text, deep=deep, confirm=confirm,
                                                force_calls=force, web=web):
                yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
        except Exception as e:      # 兜底：绝不让连接无声断掉
            payload = {"type": "error", "error": f"{type(e).__name__}: {e}"}
            yield "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/ask")
def ask_once(body: dict):
    """没有会话也想问一句：内部开一个会话跑完返回。"""
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "text_required")
    s = ai_copilot.create_session(ai_copilot.clean_title(text))
    user = ai_copilot.add_user_message(s["id"], text)
    reply = ai_copilot.respond(s["id"], text, deep=bool(body.get("deep")),
                              confirm=bool(body.get("confirm")))
    return {"session": s, "user": user, "reply": reply}
