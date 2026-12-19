import logging, urllib.request, json
from datetime import datetime, timezone
from app.config import settings
from app.indexer import search_fts

logger = logging.getLogger("workbench.ask")
SYSTEM_PROMPT = """你是一个基于本地知识库的助手。规则：
1. 只根据给定的资料回答 2. 引用格式：[n] 3. 末尾列出 Sources
4. 找不到就说"本地知识库里没有找到相关内容" """


def retrieve(query, limit=5):
    return search_fts(query, limit=limit)


def build_context(chunks):
    return "\n".join(f"[{i}] {c.get('title') or 'unnamed'}: {c['chunk_text'][:500]}"
                     for i, c in enumerate(chunks, 1))


def call_ollama(prompt, model):
    data = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
    req = urllib.request.Request(f"{settings.OLLAMA_URL}/api/generate", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read()).get("response", "")


def ask(query):
    chunks = retrieve(query, limit=5)
    now = datetime.now(timezone.utc).isoformat()
    if not chunks:
        return {"answer": "本地知识库里没有找到相关内容。", "sources": [],
                "ai_generated": True, "model": settings.LLM_MODEL,
                "generated_at": now, "ai_label": "AI 生成，请核对来源"}
    context = build_context(chunks)
    prompt = f"{SYSTEM_PROMPT}\n\n资料：\n{context}\n\n问题：{query}\n"
    try:
        answer = call_ollama(prompt, settings.LLM_MODEL)
    except Exception as e:
        logger.warning("ollama failed: %s", e)
        answer = "Ollama 不可用，以下是检索片段：\n" + context
    sources = [{"index": i+1, "file_id": c["file_id"], "version_id": c.get("version_id"),
                "chunk_id": c["id"], "title": c.get("title") or "unnamed", "matched_by": "fts"}
               for i, c in enumerate(chunks)]
    return {"answer": answer, "sources": sources, "ai_generated": True,
            "model": settings.LLM_MODEL, "generated_at": now,
            "ai_label": "AI 生成，请核对来源"}
