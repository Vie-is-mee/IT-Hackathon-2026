"""E15: CLI thử engine sparrow (logic ở ../sparrow_engine.py).

  python experiments/sparrow_ladder.py set_000266.json --time 95 [--start 0.5 --workers 4 --sep 1.02 --seed 0]
"""
import argparse
import json
import sys
import time
from pathlib import Path

NEST = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NEST))
import sparrow_engine  # noqa: E402
import validator  # noqa: E402

DATA = NEST.parent / "data" / "ITHackathon" / "train"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("case")
    ap.add_argument("--time", type=float, default=95)
    ap.add_argument("--start", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--sep", type=float, default=1.02)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--orient", default="mrr4")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    inp = json.loads((DATA / a.case).read_text())
    log, t = {}, time.time()
    out = sparrow_engine.ladder(inp, a.time, a.start, a.workers, a.sep, a.seed, log, a.orient)
    rep = validator.check(inp, out) if out else {"n_strict": 0}
    print(json.dumps(dict(case=a.case, n=rep["n_strict"], wall=round(time.time() - t, 1), **log)), flush=True)
    if a.out and out:
        Path(a.out).write_text(json.dumps(out))
