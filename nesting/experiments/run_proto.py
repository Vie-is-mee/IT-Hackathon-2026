"""Chạy omp_proto.py trên một bộ case × các mode, song song -j tiến trình (mỗi tiến trình 1 luồng), ghi jsonl.

  python experiments/run_proto.py --inputs legacy20 --modes omp,improve --budget 60 -j 4 --out exp_out/E04a.jsonl
Thứ tự công việc xen kẽ mode theo từng case để nhiễu máy chia đều.
"""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEST = HERE.parent
sys.path.insert(0, str(NEST / "benchmarks"))
from run_bench import suite  # noqa: E402


def one(job):
    f, mode, budget, extra, script = job
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    r = subprocess.run([sys.executable, str(HERE / script), str(NEST), str(f), str(budget), mode] + extra,
                       capture_output=True, text=True, env=env, cwd=NEST, timeout=budget * 3 + 120)
    line = [x for x in r.stdout.splitlines() if x.startswith("{")]
    if line:
        return json.loads(line[-1])
    return dict(file=Path(f).name, mode=mode, error=(r.stderr or r.stdout)[-2000:])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", default="legacy20")
    ap.add_argument("--modes", default="omp,improve")
    ap.add_argument("--budget", type=float, default=60)
    ap.add_argument("-j", type=int, default=4)
    ap.add_argument("--out", required=True)
    ap.add_argument("--extra", default="", help="đối số thêm cho script (vd R)")
    ap.add_argument("--script", default="omp_proto.py")
    a = ap.parse_args()
    files = suite(a.inputs)
    jobs = [(f, m, a.budget, a.extra.split() if a.extra else [], a.script) for f in files for m in a.modes.split(",")]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(a.j) as ex, open(a.out, "a", encoding="utf-8") as fo:
        for res in ex.map(one, jobs):
            fo.write(json.dumps(res, ensure_ascii=False) + "\n")
            fo.flush()
            print(json.dumps({k: res.get(k) for k in ("file", "mode", "n_greedy", "n", "valid", "U", "wall", "error")}), flush=True)
