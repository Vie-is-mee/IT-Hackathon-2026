"""E18b: So sánh có kiểm soát các cải tiến cho engine sparrow trên các ca sát nút của dev2 (thước đo liên tục: chiều dài
strip `width` ở n = n_E17 + 1, ngân sách cố định 60 s + kiểm strict validator & khoảng cách thực tế nhỏ nhất).

Các biến thể (8 nhánh):
  v0_base         : E17_B gốc (mrr4, sep=1.02, 80/20, early_termination=False)
  v1_sep          : chỉ hạ sep -> 1.005
  v2_conc         : sep=1.005 + narrow_concavity_cutoff=(0.01, 0.01)
  v3_ws_free      : curriculum warm-start mrr4 (40s: 32/8) -> free (20s: 4/16), sep=1.005
  v4_ws_free_conc : curriculum warm-start mrr4 -> free + conc=(0.01, 0.01), sep=1.005
  v5_ws_free_et   : stage 1 mrr4 early_termination=True (max 40s, conc, sep=1.005) -> phần còn lại warm-start free (25/75)
  v6_mrr4_restart : đối chứng 2x30s mrr4 (seed 0 & 1000, conc, sep=1.005), lấy min width
  v7_poly002      : sep=1.005 + conc=(0.01, 0.01) + poly_simpl_tolerance=0.002 (80/20)

Chạy:
  python experiments/e18_sparrow_sweep.py --cases set_000737.json:21 set_000170.json:20 --time 60 --out results/exp/E18b_p1.jsonl
"""
import argparse
import json
import multiprocessing as mp
import sys
import time
from pathlib import Path

NEST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NEST))

import numpy as np  # noqa: E402
import shapely  # noqa: E402
import sparrow_engine  # noqa: E402
import validator  # noqa: E402

DATA = NEST.parent / "data" / "ITHackathon" / "train"
ALL_VARS = [
    "v0_base",
    "v1_sep",
    "v2_conc",
    "v3_ws_free",
    "v4_ws_free_conc",
    "v5_ws_free_et",
    "v6_mrr4_restart",
    "v7_poly002",
    "v8_coarse_to_exact",
]


def make_inst(inp, n, orient):
    import spyrrow
    items = [
        spyrrow.Item(
            p["id"],
            sparrow_engine.item_shape(p)[0],
            demand=n * int(p["quantity"]),
            allowed_orientations=sparrow_engine.orientations(p, orient),
        )
        for p in inp["pieces"]
    ]
    return spyrrow.StripPackingInstance("x", strip_height=float(inp["W"]), items=items)


def check_gap_and_strict(inp, sol):
    placed = [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]
    out = sparrow_engine.build_output(inp, placed)
    rep_real = validator.check(inp, out)
    inp_big = dict(inp, L=max(float(inp["L"]), sol.width + 100.0))
    rep_gap = validator.check(inp_big, out)
    geoms = [shapely.geometry.Polygon(pl["vertices"]) for pl in out["placements"]]
    g = np.array(geoms, dtype=object)
    bb = shapely.bounds(g)
    boxes = shapely.box(bb[:, 0], bb[:, 1], bb[:, 2], bb[:, 3])
    tree = shapely.STRtree(boxes)
    q = shapely.box(bb[:, 0] - 2.0, bb[:, 1] - 2.0, bb[:, 2] + 2.0, bb[:, 3] + 2.0)
    ii, jj = tree.query(q, predicate="intersects")
    keep = ii < jj
    ii, jj = ii[keep], jj[keep]
    d = shapely.distance(g[ii], g[jj]) if len(ii) else np.array([999.0])
    return rep_real["valid"], rep_real["n_strict"], rep_gap["valid"], float(d.min())


def solve_warmstart_stage2(inp, n, sol1, orient2, e2, c2, workers, seed, sep, kw):
    """Warm-start stage 2 từ sol1. Nếu f32 roundtrip gây chạm 1e-5 mm trên shape_simpl (ValueError từ jagua-rs),
    tự rơi về poly_simpl_tolerance=None với sep - 0.002 (luôn là tập con chặt của shape_simpl(sep) nên đảm bảo khả thi)."""
    import spyrrow
    inst2 = make_inst(inp, n, orient2)
    try:
        cfg2 = spyrrow.StripPackingConfig(
            early_termination=False, total_computation_time=None,
            exploration_time=e2, compression_time=c2,
            num_workers=workers, seed=seed, min_items_separation=sep, **kw,
        )
        return inst2.solve(cfg2, initial_solution=sol1), "exact"
    except ValueError:
        kw2 = dict(kw)
        kw2["poly_simpl_tolerance"] = None
        kw2.pop("narrow_concavity_cutoff", None)
        sep2 = max(1.003, round(sep - 0.002, 4))
        try:
            cfg2 = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=None,
                exploration_time=e2, compression_time=c2,
                num_workers=workers, seed=seed, min_items_separation=sep2, **kw2,
            )
            return inst2.solve(cfg2, initial_solution=sol1), "nosimpl_fallback"
        except ValueError:
            # Hiếm gặp: chạy mới hoàn toàn với ngân sách còn lại và lấy kết quả tốt hơn
            cfg2 = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=e2 + c2,
                num_workers=workers, seed=seed, min_items_separation=sep, **kw,
            )
            sol2 = inst2.solve(cfg2)
            return (sol1 if sol1.width <= sol2.width else sol2), "cold_fallback"


def _worker(case, n, total_t, var, seed, workers, q):
    import spyrrow
    try:
        inp = json.loads((DATA / case).read_text(encoding="utf-8"))
        t0 = time.time()
        L = float(inp["L"])
        w_mid = None
        ws_mode = None

        if var == "v0_base":
            inst = make_inst(inp, n, "mrr4")
            cfg = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.02,
            )
            sol = inst.solve(cfg)
        elif var == "v1_sep":
            inst = make_inst(inp, n, "mrr4")
            cfg = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
            )
            sol = inst.solve(cfg)
        elif var == "v2_conc":
            inst = make_inst(inp, n, "mrr4")
            cfg = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=(0.01, 0.01),
            )
            sol = inst.solve(cfg)
        elif var in ("v3_ws_free", "v4_ws_free_conc"):
            t1 = max(2, int(round(total_t * 2 / 3)))
            kw = {}
            if var == "v4_ws_free_conc":
                kw["narrow_concavity_cutoff"] = (0.01, 0.01)
            inst1 = make_inst(inp, n, "mrr4")
            cfg1 = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=t1,
                num_workers=workers, seed=seed, min_items_separation=1.005, **kw,
            )
            sol1 = inst1.solve(cfg1)
            w_mid = sol1.width
            if sol1.width <= L:
                sol = sol1
            else:
                t2_rem = max(2, int(round(total_t - (time.time() - t0))))
                e2 = max(1, int(round(t2_rem * 0.2)))
                c2 = max(1, t2_rem - e2)
                sol, ws_mode = solve_warmstart_stage2(inp, n, sol1, "free", e2, c2, workers, seed + 100, 1.005, kw)
        elif var == "v5_ws_free_et":
            t1 = max(2, int(round(total_t * 2 / 3)))
            kw = dict(narrow_concavity_cutoff=(0.01, 0.01))
            inst1 = make_inst(inp, n, "mrr4")
            cfg1 = spyrrow.StripPackingConfig(
                early_termination=True, total_computation_time=t1,
                num_workers=workers, seed=seed, min_items_separation=1.005, **kw,
            )
            sol1 = inst1.solve(cfg1)
            w_mid = sol1.width
            if sol1.width <= L:
                sol = sol1
            else:
                t2_rem = max(2, int(round(total_t - (time.time() - t0))))
                e2 = max(1, int(round(t2_rem * 0.25)))
                c2 = max(1, t2_rem - e2)
                sol, ws_mode = solve_warmstart_stage2(inp, n, sol1, "free", e2, c2, workers, seed + 100, 1.005, kw)
        elif var == "v6_mrr4_restart":
            t1 = max(2, total_t // 2)
            kw = dict(min_items_separation=1.005, narrow_concavity_cutoff=(0.01, 0.01))
            inst1 = make_inst(inp, n, "mrr4")
            sol1 = inst1.solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=t1,
                num_workers=workers, seed=seed, **kw,
            ))
            w_mid = sol1.width
            if sol1.width <= L:
                sol = sol1
            else:
                t2 = max(2, int(round(total_t - (time.time() - t0))))
                inst2 = make_inst(inp, n, "mrr4")
                sol2 = inst2.solve(spyrrow.StripPackingConfig(
                    early_termination=False, total_computation_time=t2,
                    num_workers=workers, seed=seed + 1000, **kw,
                ))
                sol = sol1 if sol1.width <= sol2.width else sol2
        elif var == "v7_poly002":
            inst = make_inst(inp, n, "mrr4")
            cfg = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=(0.01, 0.01), poly_simpl_tolerance=0.002,
            )
            sol = inst.solve(cfg)
        elif var == "v8_coarse_to_exact":
            # Stage 1: mrr4 + outer simplification (0.001) + concavity closing (0.01, 0.01) + sep=1.006
            # Stage 2: free + exact geometry (poly_simpl=None, conc=None) + sep=1.004, warm-start từ sol1
            t1 = max(2, int(round(total_t * 2 / 3)))
            inst1 = make_inst(inp, n, "mrr4")
            sol1 = inst1.solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=t1,
                num_workers=workers, seed=seed, min_items_separation=1.006,
                narrow_concavity_cutoff=(0.01, 0.01), poly_simpl_tolerance=0.001,
            ))
            w_mid = sol1.width
            if sol1.width <= L:
                sol = sol1
                ws_mode = "stage1_pass"
            else:
                t2_rem = max(2, int(round(total_t - (time.time() - t0))))
                e2 = max(1, int(round(t2_rem * 0.2)))
                c2 = max(1, t2_rem - e2)
                inst2 = make_inst(inp, n, "free")
                try:
                    sol = inst2.solve(spyrrow.StripPackingConfig(
                        early_termination=False, total_computation_time=None,
                        exploration_time=e2, compression_time=c2,
                        num_workers=workers, seed=seed + 100, min_items_separation=1.004,
                        poly_simpl_tolerance=None, narrow_concavity_cutoff=None,
                    ), initial_solution=sol1)
                    ws_mode = "exact_stage2"
                except ValueError:
                    sol = inst2.solve(spyrrow.StripPackingConfig(
                        early_termination=False, total_computation_time=e2 + c2,
                        num_workers=workers, seed=seed + 100, min_items_separation=1.005,
                    ))
                    if sol1.width < sol.width:
                        sol = sol1
                    ws_mode = "cold_fallback"
        else:
            raise ValueError(f"unknown var: {var}")

        dt = time.time() - t0
        valid_L, n_strict, valid_gap, mgap = check_gap_and_strict(inp, sol)
        q.put(dict(
            case=case, n=n, var=var, seed=seed, time=total_t,
            width=round(sol.width, 2), w_mid=round(w_mid, 2) if w_mid is not None else None,
            ws_mode=ws_mode,
            density=round(sol.density, 4), solve_s=round(dt, 1),
            pass_L=bool(valid_L and n_strict == n), valid_gap=bool(valid_gap), min_gap=round(mgap, 6),
        ))
    except Exception as e:
        q.put(dict(case=case, n=n, var=var, error=f"{type(e).__name__}: {e}"))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="+", required=True, help="file:n")
    ap.add_argument("--time", type=int, default=60)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--variants", nargs="+", default=ALL_VARS)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out_p = Path(a.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    ctx = mp.get_context("spawn")
    for cn in a.cases:
        case, n = cn.split(":")
        for var in a.variants:
            q = ctx.Queue()
            p = ctx.Process(target=_worker, args=(case, int(n), a.time, var, a.seed, a.workers, q))
            p.start()
            rec = q.get()
            p.join()
            print(json.dumps(rec), flush=True)
            with open(out_p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
