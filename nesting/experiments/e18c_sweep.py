"""E18c: Khảo sát trực giao các tham số bổ sung của sparrow (cùng 12 ca sát nút dev2 @ 60 s, có nhánh neo c0_anchor):
  c0_anchor        : neo chung với E18b (= v2_conc: mrr4, sep=1.005, conc=(0.01,0.01), 80/20)
  c1_mix8          : mix8 (mrr4 ∪ ortho4), sep=1.005, conc=(0.01,0.01), 80/20
  c2_split65_35    : mrr4, sep=1.005, conc=(0.01,0.01), 65% explore / 35% compress
  c3_fast_sep      : mrr4, sep=1.005, conc=(0.01,0.01), iter_no_imprv_limit=120, strike_limit=2
  c4_samp_hi       : mrr4, sep=1.005, conc=(0.01,0.01), n_container_samples=80, n_focussed_samples=40
  c5_ws_50_50_exact: coarse-to-exact 50/50 (30s mrr4 simpl+conc sep=1.006 -> 30s free exact sep=1.004)
  c6_ws_80_20_exact: coarse-to-exact 80/20 (48s mrr4 simpl+conc sep=1.006 -> 12s free exact sep=1.004)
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
    "c0_anchor",
    "c1_mix8",
    "c2_split65_35",
    "c3_fast_sep",
    "c4_samp_hi",
    "c5_ws_50_50_exact",
    "c6_ws_80_20_exact",
]


def make_inst(inp, n, orient):
    import spyrrow
    L, W = float(inp["L"]), float(inp["W"])
    items = [
        spyrrow.Item(
            p["id"],
            sparrow_engine.item_shape(p)[0],
            demand=n * int(p["quantity"]),
            allowed_orientations=sparrow_engine.orientations(p, orient, L=L, W=W),
        )
        for p in inp["pieces"]
    ]
    return spyrrow.StripPackingInstance("x", strip_height=W, items=items)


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


def _worker(case, n, total_t, var, seed, workers, q):
    import spyrrow
    try:
        inp = json.loads((DATA / case).read_text(encoding="utf-8"))
        t0 = time.time()
        L = float(inp["L"])
        w_mid = None
        ws_mode = None
        conc = (0.01, 0.01)

        if var == "c0_anchor":
            sol = make_inst(inp, n, "mrr4").solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=conc,
            ))
        elif var == "c1_mix8":
            sol = make_inst(inp, n, "mix8").solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=conc,
            ))
        elif var == "c2_split65_35":
            e1 = max(1, int(round(total_t * 0.65)))
            c1 = max(1, total_t - e1)
            sol = make_inst(inp, n, "mrr4").solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=None,
                exploration_time=e1, compression_time=c1,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=conc,
            ))
        elif var == "c3_fast_sep":
            sol = make_inst(inp, n, "mrr4").solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=conc,
                iter_no_imprv_limit=120, strike_limit=2,
            ))
        elif var == "c4_samp_hi":
            sol = make_inst(inp, n, "mrr4").solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=total_t,
                num_workers=workers, seed=seed, min_items_separation=1.005,
                narrow_concavity_cutoff=conc,
                n_container_samples=80, n_focussed_samples=40,
            ))
        elif var in ("c5_ws_50_50_exact", "c6_ws_80_20_exact"):
            frac = 0.5 if var == "c5_ws_50_50_exact" else 0.8
            t1 = max(2, int(round(total_t * frac)))
            sol1 = make_inst(inp, n, "mrr4").solve(spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=t1,
                num_workers=workers, seed=seed, min_items_separation=1.006,
                narrow_concavity_cutoff=conc, poly_simpl_tolerance=0.001,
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
