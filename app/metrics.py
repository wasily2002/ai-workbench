"""Prometheus 指标：`/metrics` 输出 + 请求计数中间件。

约定：
- `REQ` 计数在中间件里埋点，label 为 path / method / status；
- `ASK` 直方图 **reserved / 未实现**（仅注册，ask 路由暂未打点）；
- `path` label 使用真实路径：带 id 的路径会产生高基数，生产应改路由模板，本期不做。
"""
from fastapi import APIRouter, Request, Response
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

REQ = Counter("wb_requests_total", "requests", ["path", "method", "status"])
ASK = Histogram("wb_ask_seconds", "ask latency")  # ASK reserved / 未实现

router = APIRouter()


@router.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def install(app):
    """注册请求计数中间件。

    注意：Starlette 后注册的 middleware 位于外层先执行；`main.py` 里必须先
    `install_metrics` 再 `install_auth`，这样 401 在进入业务与计数之前被拦下。
    """

    @app.middleware("http")
    async def _metrics_middleware(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            REQ.labels(path=request.url.path, method=request.method, status="500").inc()
            raise
        REQ.labels(path=request.url.path, method=request.method,
                   status=str(response.status_code)).inc()
        return response

    return app
