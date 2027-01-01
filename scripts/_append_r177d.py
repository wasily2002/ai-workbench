import io
p = r"D:\wasily-work\ai-workbench\docs\R177_REPORT.md"
sec = io.open(r"D:\wasily-work\ai-workbench\docs\_r177d_section.md", encoding="utf-8").read()
old = io.open(p, encoding="utf-8").read()
if "R177d 段" in old:
    print("already")
else:
    io.open(p, "w", encoding="utf-8", newline="\n").write(old.rstrip("\n") + "\n" + sec)
    print("appended")
