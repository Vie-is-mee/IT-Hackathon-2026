"""Chạy solver trên nhiều file và ghi kết quả ra CSV.

python run_batch.py --data ../data/ITHackathon/train --step 50 --time 60 --out results/batch.csv
"""
import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

from checker import check
from solver import dump, solve

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="../data/ITHackathon/train")
    ap.add_argument("--step", type=int, default=50, help="lấy mỗi file thứ step")
    ap.add_argument("--time", type=float, default=60)
    ap.add_argument("--out", default="results/batch.csv")
    ap.add_argument("--skip", type=int, default=0, help="bỏ qua k file đầu (chạy tiếp)")
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    files = sorted(Path(a.data).glob("*.json"))[:: a.step][a.skip:]
    if a.limit:
        files = files[: a.limit]
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    sol_dir = Path(a.out).parent / "solutions"
    sol_dir.mkdir(parents=True, exist_ok=True)
    new = not os.path.exists(a.out) or a.skip == 0
    with open(a.out, "w" if new else "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["file", "valid", "n", "upper_bound", "WA_mm2", "utilization", "seconds"])
        for p in files:
            inp = json.loads(p.read_text(encoding="utf-8"))
            t = time.time()
            out = solve(inp, a.time)
            el = time.time() - t
            r = check(inp, out)
            ub = int(inp["L"] * inp["W"] // r["set_area"])
            dump(out, sol_dir / p.name)
            w.writerow([p.name, r["valid"], r["n"], ub, f"{r['WA']:.2f}", f"{r['utilization']:.4f}", f"{el:.1f}"])
            f.flush()
            print(p.name, r["n"], "/", ub, f"{r['utilization']:.3f}", r["valid"], f"{el:.0f}s", flush=True)
