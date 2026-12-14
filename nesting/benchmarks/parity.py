"""Kiểm thay đổi bảo toàn kết quả: chạy Packer.run tất định (deadline=None, seed cố định), in chữ ký bố cục + thời gian.

python benchmarks/parity.py <solver_dir> <out.json> file1.json file2.json ...
Hai lần chạy (mã cũ/mới) phải có chữ ký trùng hệt; thời gian dùng để so tốc độ.
"""
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import numpy as np  # noqa: E402
import solver  # noqa: E402

CONFIGS = [dict(res=4.0, back=800, order="area", group=1, beta=1.0),
           dict(res=4.0, back=800, order="random", group=2, beta=0.7),
           dict(res=3.0, back=800, order="random", group=1, beta=1.3)]

out = {}
for f in sys.argv[3:]:
    inp = json.loads(Path(f).read_text(encoding="utf-8"))
    for ci, cfg in enumerate(CONFIGS):
        pk = solver.Packer(inp, cfg["res"], 0, cfg["back"])
        pk.beta = cfg["beta"]
        ub = int(inp["L"] * inp["W"] // pk.set_area)
        t = time.perf_counter()
        full = pk.run(ub, cfg["order"], None, np.random.default_rng(7), cfg["group"])
        el = time.perf_counter() - t
        sig = hashlib.sha256(json.dumps(pk.to_output(full), sort_keys=True).encode()).hexdigest()[:16]
        out[f"{Path(f).stem}#{ci}"] = dict(n=len(full), sig=sig, run_s=round(el, 3))
        print(Path(f).stem, ci, len(full), sig, f"{el:.2f}s", flush=True)
Path(sys.argv[2]).write_text(json.dumps(out, indent=1))
