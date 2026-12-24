import re, sys, subprocess, pathlib
p = pathlib.Path(r"D:\wasily-work\ai-workbench\hud\universe3d.html")
s = p.read_text(encoding="utf-8", errors="replace")
blocks = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", s, re.S)
print("script blocks:", len(blocks), "total chars:", sum(len(b) for b in blocks))
out = pathlib.Path(r"D:\wasily-work\ai-workbench\.tmp_syntax_check.mjs")
bad = 0
for i, b in enumerate(blocks):
    out.write_text(b, encoding="utf-8")
    r = subprocess.run(["node", "--check", str(out)], capture_output=True, text=True)
    if r.returncode != 0:
        bad += 1
        print("BLOCK", i, "FAILED\n", (r.stderr or "")[:2000])
print("bad blocks:", bad)
out.unlink(missing_ok=True)
sys.exit(1 if bad else 0)
