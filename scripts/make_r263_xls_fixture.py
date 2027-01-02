# -*- coding: utf-8 -*-
"""生成 R263 用的 .xls 测试样本（Excel 97-2003）。

只有生成这份样本才需要 xlwt；运行测试只要仓库里的 tests/fixtures/xls_sample.xls + xlrd。
    py -m pip install xlwt
"""
import os

import xlwt

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tests", "fixtures", "xls_sample.xls")

wb = xlwt.Workbook(encoding="utf-8")
s1 = wb.add_sheet("工序卡")
head = ["工序", "设备", "工时(min)", "刀具"]
for j, t in enumerate(head):
    s1.write(0, j, t)
rows = [["下料", "带锯床", 6.5, "M42 锯条"],
        ["粗铣", "立式加工中心 VMC850", 14.2, "φ12 四刃立铣刀"],
        ["精铣", "立式加工中心 VMC850", 9.8, "φ6 球刀"]]
for i, r in enumerate(rows, 1):
    for j, v in enumerate(r):
        s1.write(i, j, v)

s2 = wb.add_sheet("合计")
s2.write(0, 0, "项目")
s2.write(0, 1, "金额")
s2.write(1, 0, "合计（未税）")
s2.write(1, 1, 9740.0)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
wb.save(OUT)
print("写出", OUT, os.path.getsize(OUT), "字节")
