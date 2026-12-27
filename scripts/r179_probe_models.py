import json
import os
import sys

sys.path.insert(0, r"D:\wasily-work\ai-workbench")
os.environ.setdefault("AI_LOCAL_ENABLED", "1")
from app import ai_local  # noqa: E402

st = ai_local.status()
print(json.dumps(st, ensure_ascii=False, indent=1)[:2000])
print("--- models")
for m in ai_local.find_models():
    print(m)
print("--- current", ai_local.current_model_name())
print("--- pick", ai_local.pick_model())
