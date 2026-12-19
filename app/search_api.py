from fastapi import APIRouter
from app.indexer import search_fts, search_filename
from app.ask import ask
router = APIRouter()

@router.get("/api/search")
def search(q: str, limit: int = 20):
    return {"query": q, "hits": search_fts(q, limit=limit)}

@router.get("/api/search/files")
def search_files(q: str, limit: int = 20):
    return {"query": q, "hits": search_filename(q, limit=limit)}

@router.get("/api/search/diagnose")
def diagnose(q: str):
    return {"query": q, "fts_hits": len(search_fts(q, 5)), "file_hits": len(search_filename(q, 5))}

@router.post("/api/ask")
def api_ask(body: dict):
    import time
    from app import metrics
    t0 = time.perf_counter()
    try:
        r = ask(body.get("query", ""))
    except Exception:
        metrics.observe_ask(time.perf_counter() - t0, ok=False)
        raise
    metrics.observe_ask(time.perf_counter() - t0, ok=True)
    return r
