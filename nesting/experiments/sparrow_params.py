"""E16: so biến thể cấu hình sparrow bằng thước đo liên tục — chiều dài strip cuối với n cố định, thời gian cố định
(nhỏ hơn = tốt hơn). Mỗi biến thể một tiến trình riêng, tuần tự (không tranh CPU).

  python experiments/sparrow_params.py --cases set_000266.json:18 set_000590.json:15 --time 40 --variants free ortho4
"""
import argparse
import json
import multiprocessing as mp
import sys
import time
from pathlib import Path

NEST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NEST))
from sparrow_engine import item_shape  # noqa: E402

DATA = NEST.parent / "data" / "ITHackathon" / "train"
VARIANTS = {
    "free": dict(orient=None),
    "ortho4": dict(orient=[0, 90, 180, 270]),
    "deg45": dict(orient=[i * 45 for i in range(8)]),
    "deg180": dict(orient=[0, 180]),
    "w2": dict(orient=None, workers=2),
    "conc": dict(orient=None, cfg=dict(narrow_concavity_cutoff=(0.01, 0.01))),
    "samp": dict(orient=None, cfg=dict(n_container_samples=100, n_focussed_samples=50)),
}


def run(case, n, secs, var, seed, q):
    import spyrrow
    v = VARIANTS[var]
    inp = json.loads((DATA / case).read_text())
    items = [spyrrow.Item(p["id"], item_shape(p)[0], demand=n * int(p["quantity"]), allowed_orientations=v["orient"])
             for p in inp["pieces"]]
    inst = spyrrow.StripPackingInstance("x", strip_height=float(inp["W"]), items=items)
    cfg = spyrrow.StripPackingConfig(early_termination=False, total_computation_time=int(secs),
                                     num_workers=v.get("workers", 4), seed=seed, min_items_separation=1.02,
                                     **v.get("cfg", {}))
    t = time.time()
    sol = inst.solve(cfg)
    q.put((sol.width, sol.density, time.time() - t))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="+", required=True, help="file:n")
    ap.add_argument("--time", type=int, default=40)
    ap.add_argument("--variants", nargs="+", default=["free", "ortho4"])
    ap.add_argument("--seeds", type=int, default=1)
    ap.add_argument("--out", default=str(NEST / "results" / "exp" / "E16_sparrow_params.jsonl"))
    a = ap.parse_args()
    ctx = mp.get_context("spawn")
    for cn in a.cases:
        case, n = cn.split(":")
        for seed in range(a.seeds):
            for var in a.variants:
                q = ctx.Queue()
                p = ctx.Process(target=run, args=(case, int(n), a.time, var, seed, q))
                p.start()
                w, d, dt = q.get()
                p.join()
                rec = dict(case=case, n=int(n), var=var, seed=seed, time=a.time, width=round(w, 1), density=round(d, 4),
                           solve_s=round(dt, 1))
                print(json.dumps(rec), flush=True)
                with open(a.out, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec) + "\n")
