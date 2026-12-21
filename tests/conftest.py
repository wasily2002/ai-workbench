import os
import sys
import tempfile

# 测试使用独立工作区，绝不污染 ~/.ai-workbench
os.environ["WORKBENCH_WORKSPACE"] = os.path.join(tempfile.gettempdir(), "ai-workbench-test")
os.environ.setdefault("WORKBENCH_API_TOKEN", "")
os.environ.setdefault("ALLOW_X_USER_ID", "true")
os.environ.setdefault("COMPUTE_PROVIDER_TOKEN", "")

sys.path.insert(0, os.getcwd())

import pytest
from fastapi.testclient import TestClient

from app.db import apply_migrations

apply_migrations(verbose=False)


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
