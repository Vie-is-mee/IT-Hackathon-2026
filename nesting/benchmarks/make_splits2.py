"""Thêm split vòng 2 (14/12/2026) vào splits.json mà KHÔNG đổi legacy20/dev/holdout đã có.

holdout (150) được dùng một lần ở E13 để chốt `inc`/`rr` ⇒ các quyết định sau cần tập chưa đụng:
dev2     : 60 file từ phần chưa dùng (770 file), phân tầng như make_splits.py, seed khác
holdout2 : 150 file từ phần còn lại — chỉ chạy khi đã freeze ứng viên vòng 2
"""
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from validator import upper_bound, validate_input  # noqa: E402

DATA = HERE.parent.parent / "data" / "ITHackathon" / "train"
SEED2 = 20261215

if __name__ == "__main__":
    sp = json.loads((HERE / "splits.json").read_text(encoding="utf-8"))
    if "dev2" in sp:
        sys.exit("đã có dev2 — không tạo lại")
    used = set(sp["legacy20"]) | set(sp["dev"]) | set(sp["holdout"])
    pool = []
    for p in sorted(DATA.glob("set_*.json")):
        if p.name in used:
            continue
        s = validate_input(json.loads(p.read_text(encoding="utf-8")))
        pool.append(dict(name=p.name, pieces=sum(t["qty"] for t in s["types"].values()), U=upper_bound(s)))

    def tert(vals, v):
        a, b = sorted(vals)[len(vals) // 3], sorted(vals)[2 * len(vals) // 3]
        return 0 if v <= a else (1 if v <= b else 2)

    P, U = [r["pieces"] for r in pool], [r["U"] for r in pool]
    strata = {}
    for r in pool:
        strata.setdefault((tert(P, r["pieces"]), tert(U, r["U"])), []).append(r)
    rng = random.Random(SEED2)
    dev2, hold2 = [], []
    for k in sorted(strata):
        g = sorted(strata[k], key=lambda r: r["name"])
        rng.shuffle(g)
        share = len(g) / len(pool)
        nd, nh = round(60 * share), round(150 * share)
        dev2 += g[:nd]
        hold2 += g[nd:nd + nh]
    sp["dev2"] = sorted(r["name"] for r in dev2)
    sp["holdout2"] = sorted(r["name"] for r in hold2)
    sp["seed2"] = SEED2
    (HERE / "splits.json").write_text(json.dumps(sp, indent=1), encoding="utf-8")
    print(len(pool), {k: len(sp[k]) for k in ("legacy20", "dev", "holdout", "dev2", "holdout2")},
          "overlap", len(set(sp["dev2"]) & used), len(set(sp["holdout2"]) & (used | set(sp["dev2"]))))
