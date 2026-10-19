import sys
sys.stdout.reconfigure(encoding="utf-8")

src = open("src/workflows/jd.py", encoding="utf-8").read().splitlines()
for i, line in enumerate(src):
    if any(k in line for k in ("const norm", "const strip", "const target",
                               "const want", "u2460", "u003f", "const cands",
                               "const hit", "const row")):
        print(i + 1, repr(line))
