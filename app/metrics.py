"""Prometheus 指标：`/metrics` 输出 + 请求计数中间件。

约定：
- `REQ` 计数在中间件里埋点，label 为 path / method / status；
- `ASK` / `ASK_V2` 由 `observe_ask()` 打点（E 阶段起生效）；
- `path` label 使用真实路径：带 id 的路径会产生高基数，生产应改路由模板，本期不做。
"""
from fastapi import APIRouter, Request, Response
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

REQ = Counter("wb_requests_total", "requests", ["path", "method", "status"])
ASK = Histogram("wb_ask_seconds", "ask latency")

# ---------------- 阶段 E：业务指标 ----------------
ORDER_SUCCESS = Counter("wb_order_success_total", "成功的订单/升级动作", ["kind"])
PAY_CALLBACK = Histogram("wb_payment_callback_seconds", "支付回调处理耗时", ["provider"],
                         buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5))
ASK_V2 = Histogram("wb_ask_seconds_v2", "ask 端到端耗时（E 阶段口径）", ["stage", "result"],
                   buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30))
PACK_FAILURE = Counter("wb_pack_failure_total", "证据包校验失败次数", ["reason"])


def observe_ask(seconds: float, ok: bool = True, stage: str = "total"):
    ASK_V2.labels(stage=stage, result="ok" if ok else "error").observe(max(0.0, seconds))
    if ok:
        ASK.observe(max(0.0, seconds))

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
