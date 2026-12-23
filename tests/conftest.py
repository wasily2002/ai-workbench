import os
import shutil
import sys
import tempfile

# 测试使用独立工作区，绝不污染 ~/.ai-workbench。
# 每次 pytest 进程换一个新目录：以前固定叫 ai-workbench-test，上一轮留下的账本/样本
# 会被下一轮读到，于是 test_ledger 的 count==3 变成 6、点赞样本因"重复"而不捕获，
# 看起来像功能回归，其实是脏状态。
os.environ["WORKBENCH_WORKSPACE"] = os.path.join(
    tempfile.gettempdir(), "ai-workbench-test-%d" % os.getpid())
os.environ.setdefault("WORKBENCH_API_TOKEN", "")
os.environ.setdefault("ALLOW_X_USER_ID", "true")
# R86：生产用 WAL（后台投递线程与请求线程并发写），但测试靠"每模块还原基线库文件"
# 隔离状态，-wal/-shm 旁挂文件在 Windows 上会被未关闭句柄锁住导致还原失败。
os.environ.setdefault("WORKBENCH_JOURNAL", "DELETE")
os.environ.setdefault("COMPUTE_PROVIDER_TOKEN", "")
# R62.1：适配器选择会落盘到 ~/.ai-workbench/lora/pin.json，测试里必须指到临时目录，
# 否则本机钉住的 lora:xxx 会跨测试泄漏，让「哪个模型是当前」的断言全乱。
os.environ["AI_LORA_PIN_FILE"] = os.path.join(
    tempfile.gettempdir(), "ai-workbench-test-%d" % os.getpid(), "lora-pin.json")

sys.path.insert(0, os.getcwd())

import pytest
from fastapi.testclient import TestClient

from app.db import apply_migrations

apply_migrations(verbose=False)

# ---- 每个测试模块一份干净的库 ----
# 单进程里所有模块共用一个 metadata.db：前一个模块写进账本/样本/权重，后一个模块
# 的"初始状态"断言就全错了（账本 count==3 实测 6、负样本 penalty 期望 0 实测 0.2956、
# 点赞样本因判重而 captured=0）。这里在每个模块开始时把库还原成"只跑过迁移"的基线。
_BASELINE_DB = [None]


def _db_path() -> str:
    from app import db as _db
    return _db.DB_PATH


def _restore_baseline() -> None:
    path = _db_path()
    base = _BASELINE_DB[0]
    if base is None:
        # 基线要在「内置插件/视图插件都注册过」之后拍，否则回滚后 plugins 表是空的，
        # 后面的模块一 install 就吃 400（单独跑 test_plugins 又是绿的，极难查）。
        try:
            from app.main import app as _app  # noqa: F401  触发启动期注册
            from app.db import get_conn as _gc
            from app.plugins import ensure_builtins
            conn = _gc()
            try:
                ensure_builtins(conn)
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass
        base = path + ".baseline"
        shutil.copyfile(path, base)
        _BASELINE_DB[0] = base
        return
    # WAL 模式下旁挂文件也得一起清，否则回滚后还能读到旧事务
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(path + suffix)
        except FileNotFoundError:
            pass
    for attempt in range(5):
        try:
            shutil.copyfile(base, path)
            return
        except OSError:
            if attempt == 4:
                raise
            import time as _t
            _t.sleep(0.15)

@pytest.fixture(autouse=True, scope="module")
def _fresh_module_db(request):
    # 按「族」重置：test_evolve_gaps / _slots / _triage 是一个连续剧本，后面的用例
    # 期待前面攒下的缺口（3 个），逐模块清零反而把它们打散成 1 个；而 ledger、evolve、
    # ai、r45、plugins 这些族之间必须互不干扰。所以族变了才还原基线。
    name = request.module.__name__.split(".")[-1]
    if name.startswith("test_"):
        name = name[5:]
    family = name.split("_")[0]
    last = getattr(_fresh_module_db, "_family", None)
    if last != family:
        _restore_baseline()
        _fresh_module_db._family = family
    yield


@pytest.fixture(scope="session")
def app():
    from app.main import app as a
    return a


@pytest.fixture
def client(app):
    return TestClient(app)


@pytest.fixture
def seed_order(client):
    def _seed(amount="9.90", **kw):
        body = {"order_type": "effect", "ref_id": "demo", "buyer": "b", "seller": "s", "amount": amount}
        body.update(kw)
        r = client.post("/api/commerce/orders", json=body)
        return r.json()
    return _seed

# R29：测试固定走字面路径，向量一路单独用假 embed 验证
os.environ.setdefault('EVOLVE_EMBED', '0')
