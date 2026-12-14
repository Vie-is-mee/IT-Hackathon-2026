"""E15-proto: dùng sparrow (Gardeyn, Vanden Berghe, Wauters 2025, arXiv 2509.13329; MIT) qua spyrrow (MIT) cho bài knapsack.

Ý tưởng (quy đổi chuẩn knapsack -> chuỗi bài toán quyết định): với số bộ n, giải strip packing chiều cao W, demand mỗi
loại = n * quantity; nếu chiều dài thu được <= L thì n khả thi. Nếu > L: bỏ các mảnh vượt L rồi đếm số bộ hoàn chỉnh.
Hình tròn -> đa giác đều ngoại tiếp (lớn hơn hình thật => an toàn). Mọi lời giải đều qua validator.check (strict).

Chạy:  python experiments/sparrow_proto.py set_000040.json --n 22 --time 60 --workers 4
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

NEST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NEST))
import validator  # noqa: E402

DATA = NEST.parent / "data" / "ITHackathon" / "train"


def item_shape(p, k=64):
    if p.get("circle") or "radius" in p:
        r = p["radius"] / math.cos(math.pi / k) + 1e-6  # ngoại tiếp
        return [(r * math.cos(2 * math.pi * i / k), r * math.sin(2 * math.pi * i / k)) for i in range(k)], True
    return [tuple(map(float, v)) for v in p["vertices"]], False


def solve_n(inp, n, secs, workers, sep, seed, quiet=False):
    import spyrrow
    items, meta = [], {}
    for p in inp["pieces"]:
        shp, circ = item_shape(p)
        meta[p["id"]] = (shp, circ, p)
        items.append(spyrrow.Item(p["id"], shp, demand=n * int(p["quantity"]), allowed_orientations=None))
    inst = spyrrow.StripPackingInstance("x", strip_height=float(inp["W"]), items=items)
    cfg = spyrrow.StripPackingConfig(early_termination=False, total_computation_time=int(secs), num_workers=workers,
                                     seed=seed, min_items_separation=sep)
    t = time.time()
    sol = inst.solve(cfg)
    dt = time.time() - t
    return sol, meta, dt


def to_output(inp, sol, meta):
    """Đặt lại mảnh gốc theo (rotation, translation); bỏ mảnh vượt L; gán vào bộ theo số lượng."""
    L = float(inp["L"])
    placed = {}
    for pi in sol.placed_items:
        shp, circ, p = meta[pi.id]
        a = math.radians(pi.rotation)
        c, s = math.cos(a), math.sin(a)
        tx, ty = pi.translation
        if circ:
            xs = [(tx, ty)]
            right = tx + p["radius"]
            d = {"piece_id": p["id"], "center": [tx, ty]}
        else:
            xs = [(c * x - s * y + tx, s * x + c * y + ty) for x, y in shp]
            right = max(x for x, _ in xs)
            d = {"piece_id": p["id"], "vertices": [[x, y] for x, y in xs]}
        if right <= L:
            placed.setdefault(p["id"], []).append((right, d))
    q = {p["id"]: int(p["quantity"]) for p in inp["pieces"]}
    nset = min(len(placed.get(k, [])) // v for k, v in q.items())
    out = []
    for k, v in q.items():
        lst = sorted(placed.get(k, []), key=lambda r: r[0])[: nset * v]  # giữ mảnh bên trái nhất
        for i, (_, d) in enumerate(lst):
            out.append(dict(d, set_id=i // v + 1))
    return {"placements": out}, nset


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case")
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--time", type=float, default=60)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--sep", type=float, default=1.02)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    inp = json.loads((DATA / a.case).read_text())
    sol, meta, dt = solve_n(inp, a.n, a.time, a.workers, a.sep, a.seed)
    out, nset = to_output(inp, sol, meta)
    rep = validator.check(inp, out)
    print(json.dumps(dict(case=a.case, n_try=a.n, width=round(sol.width, 2), density=round(sol.density, 4),
                          solve_s=round(dt, 1), n_sets=nset, n_strict=rep["n_strict"], n_errors=len(rep["errors"]),
                          errors=rep["errors"][:3])))
    if a.out:
        Path(a.out).write_text(json.dumps(out))


if __name__ == "__main__":
    main()
