"""A/B ghép cặp trên cùng máy: với mỗi case chạy cả A và B liền nhau (đảo thứ tự AB/BA xen kẽ để triệt trôi máy).

  python benchmarks/ab_interleave.py --split dev --slice 0:30 --time 100 --run-a E08_A --run-b E08_B \
      --override-b '{"inc": true}'
Mỗi lần gọi run_bench cho 1 case (resume ghi thêm vào cùng run-id).
"""
import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data" / "ITHackathon" / "train"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--slice", default="0:60")
    ap.add_argument("--time", type=float, default=100)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--run-a", required=True)
    ap.add_argument("--run-b", required=True)
    ap.add_argument("--extra-a", default="")
    ap.add_argument("--extra-b", default="")
    ap.add_argument("--override-a", default="", help="JSON cho solver --override (nguyên chuỗi)")
    ap.add_argument("--override-b", default="")
    ap.add_argument("--solver-dir-a", default="", help="Thư mục solver riêng cho nhánh A (mặc định: repo hiện tại)")
    ap.add_argument("--solver-dir-b", default="", help="Thư mục solver riêng cho nhánh B (mặc định: repo hiện tại)")
    ap.add_argument("--hard-timeout", type=float, default=120.0)
    a = ap.parse_args()
    sp = json.loads((HERE / "splits.json").read_text(encoding="utf-8"))
    i0, i1 = (int(x) for x in a.slice.split(":"))
    files = sp[a.split][i0:i1]
    for k, f in enumerate(files):
        arms = [
            (a.run_a, a.extra_a, a.override_a, a.solver_dir_a),
            (a.run_b, a.extra_b, a.override_b, a.solver_dir_b),
        ]
        if k % 2:
            arms.reverse()
        for run_id, extra, ov, sdir in arms:
            cmd = [sys.executable, str(HERE / "run_bench.py"), "--run-id", run_id, "--inputs", str(DATA / f),
                   "--time", str(a.time), "--workers", str(a.workers), "--hard-timeout", str(a.hard_timeout)]
            if sdir:
                cmd += ["--solver-dir", sdir]
            tail_args = shlex.split(extra) if extra else []
            if ov:
                tail_args += ["--override", ov]
            if tail_args:
                cmd += ["--"] + tail_args
            r = subprocess.run(cmd, capture_output=True, text=True)
            tail = [x for x in r.stdout.splitlines() if "n=" in x][-1:] or [r.stderr[-300:]]
            print(run_id, f, tail[0], flush=True)
