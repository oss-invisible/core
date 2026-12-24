"""The page on the official retail Firefox, two launches: python run.py <install folder> <out folder>."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run_retail_capture as rrc  # noqa: E402

install, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
ok = True
for n in (1, 2):
    summary = rrc.run(install, out / str(n), ["1"], 300.0, page=HERE / "page.html")
    f = out / str(n) / "dpr1.json"
    print("launch", n, f.read_text(encoding="utf-8") if f.is_file() else "missing")
    ok = ok and rrc.succeeded(summary)
sys.exit(0 if ok else 1)
