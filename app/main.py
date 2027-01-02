import importlib, logging, os, pkgutil, threading
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.auth_middleware import install as install_auth_middleware
from app.metrics import install as install_metrics

logger = logging.getLogger("workbench")


@asynccontextmanager
async def lifespan(app):
    fanout_task = None
    plugin_tick = None
    # R92：先对库做一次体检。代码升级到 103、库还停在 102 时，接口不会报「迁移没跑」，
    # 只会抛 no such table → 500；本地单用户没有 DBA，所以这里直接补齐并记账。
    try:
        from app import schema_guard
        rep = schema_guard.ensure()
        if rep.get("applied"):
            logger.warning("schema 自动补迁移：%s → v%s", ",".join(rep["applied"]), rep.get("version"))
        elif rep.get("failed"):
            logger.error("schema 补迁移失败：%s", rep["failed"])
    except Exception as e:
        logger.error("schema guard skip: %s", e)
    try:
        from app import mail_client
        n = mail_client.repair_att_paths()
        if n:
            logger.warning("附件路径校正：%s 条（工作目录搬过后库里的绝对路径过期）", n)
    except Exception as e:
        logger.warning("att path repair skip: %s", e)
    try:
        from app.tasks_boot import start_all
        await start_all()
        logger.info("background tasks started")
    except Exception as e:
        logger.warning("tasks_boot skip: %s", e)
    try:
        # R85：撤回投递队列的后台线程（撤链只入队，投递与重试在这里跑）
        from app import revpush
        revpush.start_worker()
        logger.info("revocation push worker started")
    except Exception as e:
        logger.warning("revpush worker skip: %s", e)
    try:
        # R88：撤回中继的收件线程（只出站）。RELAY_URL 没配就什么也不做——
        # 没有中继的部署与 R87 完全一致，这是"可选加装"而不是"强制改道"。
        from app import revrelay
        if revrelay.start_worker():
            logger.info("revocation relay client started")
    except Exception as e:
        logger.warning("revrelay client skip: %s", e)
    try:
        # 世界事件流 fanout（阶段 A）：轮询 world_events 广播到 /ws/worlds/{id}
        from app.ws_world import fanout_loop
        fanout_task = asyncio.create_task(fanout_loop())
    except Exception as e:
        logger.warning("ws_world fanout skip: %s", e)
    try:
        # L3 插件运行时：5s 巡检启用中的 sim 插件（v5.0 P1；tasks_boot 里另有 world_tick 兜底）
        from app.plugins import tick_loop
        plugin_tick = asyncio.create_task(tick_loop())
    except Exception as e:
        logger.warning("plugin tick loop skip: %s", e)
    try:
        # R254：汇率真实源。报价方按日更新，服务起来顺手拉一次（缓存 6 小时内不重复拉），
        # 免得报表要等「有人打开财务页」才有真实汇率。外网不可达时只写失败状态，不影响启动。
        from app import fx_source
        if fx_source.refresh_in_background_if_stale():
            logger.info("fx live refresh scheduled")
    except Exception as e:
        logger.warning("fx live refresh skip: %s", e)
    try:
        # R40：OCR 首次调用要初始化 onnxruntime（实测冷启动 ~45 s），        # 放到后台线程预热，别让第一个拖扫描件的人白等
        if os.getenv("OCR_WARMUP", "1") not in ("0", "false"):
            def _warm():
                try:
                    from app import doc_read
                    if doc_read.ocr_ready():
                        doc_read._engine()
                        logger.info("ocr engine warmed")
                except Exception as e:
                    logger.warning("ocr warmup skip: %s", e)
            threading.Thread(target=_warm, daemon=True).start()
    except Exception as e:
        logger.warning("ocr warmup setup skip: %s", e)
    try:
        yield
    finally:
        if plugin_tick:
            plugin_tick.cancel()
        if fanout_task:
            fanout_task.cancel()
        try:
            from app import revpush
            revpush.stop_worker()
        except Exception:
            pass
        try:
            from app import revrelay
            revrelay.stop_worker()
        except Exception:
            pass
        try:
            from app.tasks_boot import stop_all
            await stop_all()
        except Exception:
            pass


app = FastAPI(title="AI Workbench", version="0.2", lifespan=lifespan)

# R252：启动时没挂上的 `*_api` 模块名。健康检查与 /hud/status.html 会直接列出来 ——
# 以前这类失败只写日志，页面上表现为「链数据读取失败：Not Found」，看不出根因。
ROUTER_FAILURES: list[str] = []

# 中间件注册顺序：Starlette 后注册者位于外层先执行。
# 先 install_metrics 再 install_auth，使 auth 位于最外层：
# 未认证请求在进入业务与指标统计前即被 401 拦截。
install_metrics(app)
install_auth_middleware(app)


@app.middleware("http")
async def no_store_html(request, call_next):
    """HTML 一律不缓存：前端改版后用户刷新即生效，避免拿到旧登录页/旧 HUD。"""
    response = await call_next(request)
    if request.url.path.endswith(".html") or request.url.path in ("/", "/hud", "/hud/"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    return response


def _autoload_routers():
    try:
        import app as app_pkg
    except Exception as e:
        logger.warning("app package import failed: %s", e)
        ROUTER_FAILURES.append("app:" + str(e))
        return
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
                ROUTER_FAILURES.append(name)


_autoload_routers()

# 非 *_api 命名的路由需显式挂载：世界事件流 /ws/worlds/{world_id}（阶段 A）
try:
    from app import ws_world
    app.include_router(ws_world.router)
    logger.info("router included: app.ws_world")
except Exception as e:
    logger.warning("ws_world router load failed: %s", e)


@app.get("/api/health")
def health():
    import sqlite3
    from app.db import DB_PATH
    reasons = []
    tasks_running = 0
    alerts_24h = 0
    try:
        c = sqlite3.connect(DB_PATH)
        files = c.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        chunks = c.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        schema = c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        try:
            alerts_24h = c.execute(
                "SELECT COUNT(*) FROM quota_alerts WHERE COALESCE(notified_at, alert_date) >= datetime('now','-1 day')"
            ).fetchone()[0]
        except sqlite3.Error:
            alerts_24h = 0
        c.close()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    # 后台任务存活（同进程内检查；跨进程部署需换心跳表，见 RECEIPT_2_0 偏差说明）
    try:
        from app.tasks_boot import TASKS, _tasks
        tasks_running = sum(1 for t in _tasks if not t.done())
        # _tasks 为空说明调度器尚未启动（如 ASGI 未走 lifespan），不算降级
        if _tasks and tasks_running < len(TASKS):
            reasons.append(f"tasks_registered_lt_expected:{tasks_running}/{len(TASKS)}")
    except Exception:
        pass
    if alerts_24h:
        reasons.append(f"quota_alerts_24h:{alerts_24h}")
    # R92：库落后于代码是「降级」，必须让调用方一眼看见（以前只有一个易误读的计数）
    try:
        from app import schema_guard
        sch = schema_guard.health_fields()
    except Exception as e:
        sch = {"schema_ok": False, "schema_error": str(e)}
    if sch.get("schema_ok") is False:
        if sch.get("schema_pending"):
            reasons.append("schema_pending:" + ",".join(sch["schema_pending"]))
        else:
            reasons.append("schema_error:" + str(sch.get("schema_error") or "unknown"))
    # R252：整片接口没挂上（启动时 `*_api` 路由加载失败）以前完全看不见 ——
    # 表现就是页面弹「链数据读取失败：Not Found」，用户以为链坏了，其实是进程没挂路由。
    # 这里把失败模块名列出来，前端一看就知道该重启进程。
    failed = list(ROUTER_FAILURES)
    if failed:
        reasons.append("routers_failed:" + ",".join(failed))
    return {"ok": True, "files": files, "chunks": chunks,
            "schema_versions": schema, "db": DB_PATH,
            "degraded": bool(reasons), "degraded_reasons": reasons,
            "routers_failed": failed,
            "tasks_running": tasks_running, "quota_alerts_24h": alerts_24h, **sch}


WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web")
if os.path.isdir(WEB_DIR):
    @app.get("/status.html")
    def status_gone():
        """R245：状态页搬进工作台（`/hud/status.html`），老地址一律 307 过去。

        旧页是浅色独立页（web/status.html），既没有左侧菜单，也不在工作台里 —— 点进来
        像掉出了工作台。现在页面本体在 hud 里、带统一外壳，这里只留跳转；
        `/static/status.html` 那条历史链接同理（app.html 里的入口也改成新地址）。
        这两条必须声明在 `/static` 静态挂载之前。
        """
        return RedirectResponse("/hud/status.html", status_code=307)

    @app.get("/static/status.html")
    def static_status_gone():
        return RedirectResponse("/hud/status.html", status_code=307)

    # R251：浅色独立页收壳 —— 页面本体全部搬进工作台（带左侧菜单、同一套蓝黑），
    # 旧地址一律 307 过去，书签/文档里的老链接点进来不会撞 404，也不会掉出工作台。
    #   app.html        → 首页（旧版浅色外壳，菜单里的「工作台概览」已摘掉）
    #   admin.html      → /hud/admin.html（审批与举报，本轮新做的工作台版）
    #   inbox.html      → /hud/inbox.html（网页收藏；邮件在 /hud/mail.html）
    #   invoices.html   → /hud/finance.html（发票与红冲，财务页里本来就有）
    #   六个过渡 stub   → 各自真正的落点
    _LEGACY = {
        "app": "/hud/home.html",
        "admin": "/hud/admin.html",
        "inbox": "/hud/inbox.html",
        "invoices": "/hud/finance.html",
        "index": "/hud/home.html",
        "dashboard": "/hud/home.html",
        "licensing": "/hud/pay.html",
        "compliance": "/hud/finance.html",
        "rules": "/hud/settings.html",
        "universe": "/hud/universe3d.html?enter=1",
        "world_runner": "/hud/universe3d.html?enter=1",
    }

    @app.get("/static/{page}.html")
    def static_legacy_gone(page: str):
        """老浅色页的 /static 链接：文件已删，按表跳进工作台对应页。"""
        target = _LEGACY.get(os.path.basename(page or "").lower())
        if not target:
            return JSONResponse({"detail": "page_not_found"}, status_code=404)
        return RedirectResponse(target, status_code=307)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    @app.get("/")
    def root():
        """R237：根路径默认进「我自己的世界」；R248 起落点可在设置 › 外观里改。

        R174 时 `/` 给的是 home.html（世界入口 + 工作台主页卡 + 快捷入口），本意是
        「别让输地址的人只看到一堆卡片」。但实际用起来那一页仍然是个目录：进世界还要
        再点一次按钮，而世界里的第一块屏本来就是工作台主页。所以按用户口径改成
        默认落点 = 3D 世界（?enter=1 与「我的世界」菜单项同一个地址），home.html
        退成二级页，左侧菜单第二项「首页」可进。
        R248：这项从写死改成读 settings 里的 ui.prefs.landing（设置 › 外观 › 打开工作台先到），
        默认值仍是 3D 世界，所以不配也是原行为。
        """
        try:
            from app.ui_prefs_api import landing_href
            href = landing_href()
        except Exception:
            href = "/hud/universe3d.html?enter=1"
        return RedirectResponse(href, status_code=307)

    @app.get("/{page}.html")
    def html_page(page: str):
        """让 /login.html、/status.html 等按手册文档里的裸路径直接可开（防目录穿越）。"""
        safe = os.path.basename(page)
        target = os.path.join(WEB_DIR, f"{safe}.html")
        if not os.path.exists(target):
            # R251：文件已删的老浅色页，按 _LEGACY 表跳进工作台；表里没有才 404。
            legacy = _LEGACY.get(str(safe).lower())
            if legacy:
                return RedirectResponse(legacy, status_code=307)
            return JSONResponse({"detail": "page_not_found"}, status_code=404)
        return FileResponse(target)


HUD_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "hud")
if os.path.isdir(HUD_DIR):
    # 阶段 D6：太空游戏化 HUD（驾驶舱 / 星图 / PC 控制）
    @app.get("/hud/machining.html")
    def hud_machining_gone():
        """R244：加工仿真（CNC 材料/工艺/机床/刀路）已从工作台整体删除。

        这块能力属于致远时代官网的报价系统（/quote 的加工仿真页签），工作台里再摆一份
        就是两套设备库、两套费率，早晚互相打脸。文件已删，这里只留一条**跳转**，
        让老书签/收藏点进来不会撞 404，而是直接落到首页。
        路由必须声明在 `/hud` 静态挂载之前，才抢得到这条路径。
        """
        return RedirectResponse("/hud/home.html", status_code=307)

    @app.get("/hud/crm.html")
    def hud_crm_gone():
        """R251：商机（询盘 → 加工/外贸报价单 xlsx → 跟进）整套删除。

        用户口径是「商机不要了」，而且这条线本来就是 CNC 报价的业务，属于致远时代官网
        报价系统那边；工作台里再留一份，等于又一个进不去的死入口。页面与后端
        （`hud/crm.html`、`hud/crm.js`、`app/crm_api.py`）都删了，这里只留跳转到邮件页 ——
        询盘往来本来就在邮件里。
        """
        return RedirectResponse("/hud/mail.html", status_code=307)

    # R263：R242 撤下的三页统一「真删」——驾驶舱 / 微观 / 意识体。
    # 页面文件已删（hud/index.html、hud/micro.html、hud/entity.html），这里只留跳转，
    # 让老书签点进来落到今天该去的地方，而不是 404。必须声明在 `/hud` 静态挂载之前。
    @app.get("/hud/index.html")
    def hud_index_gone():
        """驾驶舱（地表开车 + 遥测）—— 开车已经并进「我的世界」的地表场景。"""
        return RedirectResponse("/hud/home.html", status_code=307)

    @app.get("/hud/micro.html")
    def hud_micro_gone():
        """微观（厘米级六轴机械臂抓放）—— 用户明确「不要微观」，页面与入口一并清掉，
        机械臂正逆解与抓放规划仍在 `app/micro.py`（世界里的物件摆放要用），只是不再单占一页。"""
        return RedirectResponse("/hud/home.html", status_code=307)

    @app.get("/hud/entity.html")
    def hud_entity_gone():
        """意识体（给动物/人/车建 DID 身份）—— 身份登记走门牌号链，不再单独一页。"""
        return RedirectResponse("/hud/chain3d.html", status_code=307)

    @app.get("/hud")
    @app.get("/hud/")
    def hud_dir_gone():
        """以前 `/hud/` 由静态挂载的 `html=True` 兜到 `index.html`；那个文件删了，
        目录地址得自己接住，否则点 `/hud/` 会掉进 404。"""
        return RedirectResponse("/hud/home.html", status_code=307)

    app.mount("/hud", StaticFiles(directory=HUD_DIR, html=True), name="hud")
SITE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "site")
if os.path.isdir(SITE_DIR):
    # 阶段 D8：讲解站（静态页可直接打开，也挂到 /site）
    app.mount("/site", StaticFiles(directory=SITE_DIR, html=True), name="site")


# 浏览器每次都会来要 favicon，之前一路 404，控制台里挂着一条红字像页面坏了。
# 用内联 SVG（蓝黑底 + 蓝色方块），不额外落一个二进制文件。
_FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#070d1b"/>'
    '<rect x="7" y="7" width="8" height="8" fill="#2f6bff"/>'
    '<rect x="17" y="7" width="8" height="8" fill="#5c8cff"/>'
    '<rect x="7" y="17" width="8" height="8" fill="#5c8cff"/>'
    '<rect x="17" y="17" width="8" height="8" fill="#eaf1ff"/>'
    '</svg>'
)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(content=_FAVICON, media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("WORKBENCH_API_PORT", "8000"))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=False)
