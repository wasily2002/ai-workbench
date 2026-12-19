import importlib, logging, os, pkgutil
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.auth_middleware import install as install_auth_middleware
from app.metrics import install as install_metrics

logger = logging.getLogger("workbench")


@asynccontextmanager
async def lifespan(app):
    try:
        from app.tasks_boot import start_all
        await start_all()
        logger.info("background tasks started")
    except Exception as e:
        logger.warning("tasks_boot skip: %s", e)
    try:
        yield
    finally:
        try:
            from app.tasks_boot import stop_all
            await stop_all()
        except Exception:
            pass


app = FastAPI(title="AI Workbench", version="0.2", lifespan=lifespan)

# 中间件注册顺序：Starlette 后注册者位于外层先执行。
# 先 install_metrics 再 install_auth，使 auth 位于最外层：
# 未认证请求在进入业务与指标统计前即被 401 拦截。
install_metrics(app)
install_auth_middleware(app)


def _autoload_routers():
    try:
        import app as app_pkg
    except Exception as e:
        logger.warning("app package import failed: %s", e); return
    for _, name, _ in pkgutil.iter_modules(app_pkg.__path__):
        if name.endswith("_api"):
            try:
                mod = importlib.import_module(f"app.{name}")
                router = getattr(mod, "router", None)
                if router:
                    app.include_router(router)
                    logger.info("router included: app.%s", name)
            except Exception as e:
                logger.warning("router load failed %s: %s", name, e)


_autoload_routers()


@app.get("/api/health")
def health():
    import sqlite3
    from app.db import DB_PATH
    try:
        c = sqlite3.connect(DB_PATH)
        files = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        chunks = c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        schema = c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        c.close()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "files": files, "chunks": chunks,
            "schema_versions": schema, "db": DB_PATH}


WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web")
if os.path.isdir(WEB_DIR):
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/")
    def root():
        app_html = os.path.join(WEB_DIR, "app.html")
        if os.path.exists(app_html):
            return FileResponse(app_html)
        return {"detail": "web/app.html not created yet"}

    @app.get("/{page}.html")
    def html_page(page: str):
        """让 /login.html、/status.html 等按手册文档里的裸路径直接可开（防目录穿越）。"""
        safe = os.path.basename(page)
        target = os.path.join(WEB_DIR, f"{safe}.html")
        if not os.path.exists(target):
            return JSONResponse({"detail": "page_not_found"}, status_code=404)
        return FileResponse(target)


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("WORKBENCH_API_PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=False)
