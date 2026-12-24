"""The page on the official retail Firefox at the scales 1 and 1.5: python run.py <install folder> <out folder>."""
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run_retail_capture as rrc  # noqa: E402

install, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
summary = rrc.run(install, out, ["1", "1.5"], 300.0, page=HERE / "page.html")
for name in ("dpr1.json", "dpr1.5.json"):
    print(name, (out / name).read_text(encoding="utf-8") if (out / name).is_file() else "missing")
font = Path("C:/Windows/Fonts/LeelawUI.ttf")
print("runner LeelawUI.ttf", hashlib.sha256(font.read_bytes()).hexdigest()[:16], font.stat().st_size)
sys.exit(0 if rrc.succeeded(summary) else 1)
