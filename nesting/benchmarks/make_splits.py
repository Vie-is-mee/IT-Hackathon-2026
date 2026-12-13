"""Tạo split cố định cho benchmark (chạy một lần, kết quả commit vào benchmarks/splits.json).

legacy20 : file 0, 50, ..., 950 (đã dùng để tune ở B0 — không phải held-out)
dev      : 60 file, phân tầng theo (số mảnh/bộ, cận trên U), không gồm legacy20
holdout  : 150 file, phân tầng như trên, tách rời dev — KHÔNG dùng để tune, chỉ chạy khi đã freeze ứng viên
Hash file chỉ dùng cho provenance offline; solver không bao giờ đọc file này.
"""
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from validator import upper_bound, validate_input  # noqa: E402

DATA = HERE.parent.parent / "data" / "ITHackathon" / "train"
SEED = 20261214


def main():
    files = sorted(DATA.glob("set_*.json"))
    rows = []
    for p in files:
        s = validate_input(json.loads(p.read_text(encoding="utf-8")))
        npc = sum(t["qty"] for t in s["types"].values())
        rows.append(dict(name=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest(), pieces=npc,
                         U=upper_bound(s), types=len(s["types"])))
    legacy = {f"set_{i:06d}.json" for i in range(0, 1000, 50)}
    pool = [r for r in rows if r["name"] not in legacy]

    def tert(vals, v):
        a, b = sorted(vals)[len(vals) // 3], sorted(vals)[2 * len(vals) // 3]
        return 0 if v <= a else (1 if v <= b else 2)

    P = [r["pieces"] for r in pool]
    U = [r["U"] for r in pool]
    strata = {}
    for r in pool:
        strata.setdefault((tert(P, r["pieces"]), tert(U, r["U"])), []).append(r)
    rng = random.Random(SEED)
    dev, hold = [], []
    for k in sorted(strata):
        g = sorted(strata[k], key=lambda r: r["name"])
        rng.shuffle(g)
        share = len(g) / len(pool)
        nd, nh = round(60 * share), round(150 * share)
        dev += g[:nd]
        hold += g[nd:nd + nh]
    out = dict(seed=SEED, note=__doc__.strip().splitlines()[0],
               legacy20=sorted(legacy), dev=sorted(r["name"] for r in dev), holdout=sorted(r["name"] for r in hold),
               hashes={r["name"]: r["sha256"] for r in rows})
    (HERE / "splits.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print({k: len(v) for k, v in out.items() if isinstance(v, list)})


if __name__ == "__main__":
    main()
