# -*- coding: utf-8 -*-
"""R180 诊断：为什么一句无关的话也召回了 image.see。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import ai_kernel  # noqa: E402

for q in ["这台机器今天表现怎么样啊哈哈", "顺便问一下天气怎么样", "你好"]:
    print(f"\nQ: {q}")
    for p in ai_kernel.recall(q, k=6):
        print(f"   {p['score']:.2f}  {p['tool']}  ({p.get('why')})")
