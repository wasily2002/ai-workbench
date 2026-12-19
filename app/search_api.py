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
    return ask(body.get("query", ""))
