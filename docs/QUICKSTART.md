# 快速开始

```powershell
git clone <repo> ai-workbench; cd ai-workbench
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt

python -c "from app.db import apply_migrations; print(apply_migrations())"
python -m app.main
```

打开 http://127.0.0.1:8000/static/app.html

## 第一次使用

1. `/static/login.html` 注册账号（自动授予 `creator` 角色）
2. 「搜索 / AI」页导入文件：`POST /api/files/import {"path": "D:\\docs\\a.md"}`
3. 「授权」页创建订单 → 回调 mock：`python scripts/mock_callback.py --out-trade-no OTN...`
4. 「合规」页查看快照与证据包

## 常用脚本

```powershell
python scripts/doctor.py          # 环境体检
python scripts/check_migrations.py
python scripts/schema_check.py
python scripts/acceptance_matrix.py
python -m pytest -q
```
