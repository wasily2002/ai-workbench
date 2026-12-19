import os, sys
sys.path.insert(0, os.getcwd())
from app.db import apply_migrations
from app.importer import import_file
print("migrations:", apply_migrations())
demo_dir = os.path.expanduser("~/.ai-workbench/demo")
os.makedirs(demo_dir, exist_ok=True)
sample = os.path.join(demo_dir, "sample.md")
with open(sample, "w", encoding="utf-8") as f:
    f.write("# 示例文档\n\n这是演示用的本地知识库文档。\n\n包含中文分词测试。\n")
print("import:", import_file(sample, source_type="demo"))
