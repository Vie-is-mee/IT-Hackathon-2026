"""Benchmark harness: chạy solver như tiến trình riêng, đo wall-clock end-to-end, RSS đỉnh,
kill cả cây tiến trình khi quá hard timeout, rồi chấm bằng validator độc lập (strict + lenient).

Ví dụ:
  python benchmarks/run_bench.py --run-id E00_B0_t60 --solver-dir ../../wt_b0/nesting \
      --inputs legacy20 --time 60 --workers 4

Kết quả: results/runs/<run_id>/{manifest.json, records.jsonl, outputs/, logs/, summary.json}
Không ghi đè run đã có (resume: bỏ qua case đã có record, trừ --force).
"""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import psutil

HERE = Path(__file__).resolve().parent
NEST = HERE.parent
sys.path.insert(0, str(NEST))

from validator import load_json_strict, score_output  # noqa: E402

DATA = NEST.parent / "data" / "ITHackathon" / "train"
HARD_TIMEOUT = 120.0


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def suite(name):
    if name == "legacy20":
        return [DATA / f"set_{i:06d}.json" for i in range(0, 1000, 50)]
    if name.startswith("split:"):  # split:dev, split:holdout, split:legacy20 (benchmarks/splits.json)
        sp = json.loads((HERE / "splits.json").read_text(encoding="utf-8"))
        return [DATA / x for x in sp[name[6:]]]
    if name.startswith("file:"):
        return [Path(x.strip()) for x in Path(name[5:]).read_text().splitlines() if x.strip()]
    return [Path(x) for x in name.split(",")]


def kill_tree(proc):
    try:
        parent = psutil.Process(proc.pid)
        kids = parent.children(recursive=True)
    except psutil.NoSuchProcess:
        return
    for k in kids + [parent]:
        try:
            k.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(kids + [parent], timeout=5)


def run_one(solver_dir, inp, out, log, time_budget, workers, extra):
    cmd = [sys.executable, "solver.py", str(inp), str(out), "--time", str(time_budget), "-v"]
    if workers:
        cmd += ["--workers", str(workers)]
    cmd += extra
    t0 = time.monotonic()
    with open(log, "w", encoding="utf-8") as lf:
        proc = subprocess.Popen(cmd, cwd=solver_dir, stdout=lf, stderr=subprocess.STDOUT)
        pp = psutil.Process(proc.pid)
        peak, timed_out = 0, False
        while proc.poll() is None:
            if time.monotonic() - t0 > HARD_TIMEOUT:
                timed_out = True
                kill_tree(proc)
                break
            try:
                rss = sum(x.memory_info().rss for x in [pp] + pp.children(recursive=True))
                peak = max(peak, rss)
            except psutil.Error:
                pass
            time.sleep(0.1)
        proc.wait()
    return dict(rc=proc.returncode, wall_s=time.monotonic() - t0, peak_rss_mb=peak / 2**20,
                timed_out=timed_out, cmd=cmd)


def main():
    global HARD_TIMEOUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--solver-dir", default=str(NEST))
    ap.add_argument("--inputs", default="legacy20")
    ap.add_argument("--time", type=float, default=60)
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--note", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--hard-timeout", type=float, default=HARD_TIMEOUT,
                    help="chỉ cho thí nghiệm chẩn đoán ngân sách dài; mặc định 120 s theo đề")
    ap.add_argument("extra", nargs="*", help="tham số thêm cho solver (sau --)")
    a = ap.parse_args()
    HARD_TIMEOUT = a.hard_timeout

    run_dir = NEST / "results" / "runs" / a.run_id
    (run_dir / "outputs").mkdir(parents=True, exist_ok=True)
    (run_dir / "logs").mkdir(exist_ok=True)
    files = suite(a.inputs)
    solver_dir = Path(a.solver_dir).resolve()
    src = {p.name: sha256(p) for p in sorted(solver_dir.glob("*.py"))}
    man = dict(run_id=a.run_id, started=time.strftime("%Y-%m-%d %H:%M:%S"), solver_dir=str(solver_dir),
               solver_src_sha256=src, inputs=a.inputs, n_inputs=len(files), time=a.time, workers=a.workers,
               extra=a.extra, hard_timeout=HARD_TIMEOUT, note=a.note,
               env=dict(python=sys.version, platform=platform.platform(), cpu=platform.processor(),
                        logical_cpus=os.cpu_count(), ram_gb=round(psutil.virtual_memory().total / 2**30, 1)))
    try:
        import numpy, scipy, shapely
        man["env"].update(numpy=numpy.__version__, scipy=scipy.__version__, shapely=shapely.__version__,
                          geos=shapely.geos_version_string)
    except Exception:
        pass
    mp = run_dir / "manifest.json"
    if not mp.exists():
        mp.write_text(json.dumps(man, indent=1, ensure_ascii=False), encoding="utf-8")

    rec_path = run_dir / "records.jsonl"
    done = set()
    if rec_path.exists() and not a.force:
        done = {json.loads(l)["file"] for l in rec_path.read_text(encoding="utf-8").splitlines() if l.strip()}
    for inp in files:
        if inp.name in done:
            continue
        out = run_dir / "outputs" / inp.name
        if out.exists():
            out.unlink()
        r = run_one(solver_dir, inp, out, run_dir / "logs" / (inp.stem + ".log"), a.time, a.workers, a.extra)
        spec = load_json_strict(inp.read_text(encoding="utf-8"))
        sc = score_output(spec, out if out.exists() else None, timed_out=r["timed_out"] or r["wall_s"] > HARD_TIMEOUT)
        rec = dict(file=inp.name, input_sha256=sha256(inp), **{k: v for k, v in r.items() if k != "cmd"},
                   valid=sc["valid"], n_raw=sc["n_raw"], n_strict=sc["n_strict"], WA_raw=sc["WA_raw"],
                   WA_strict=sc["WA_strict"], upper_bound=sc["upper_bound"], set_area=sc["set_area"],
                   n_errors=len(sc["errors"]), errors=sc["errors"][:5], validate_s=sc["validate_s"])
        with open(rec_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"{inp.name} n={sc['n_strict']}/{sc['upper_bound']} valid={sc['valid']} "
              f"wall={r['wall_s']:.1f}s rss={r['peak_rss_mb']:.0f}MB", flush=True)

    recs = [json.loads(l) for l in rec_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    walls = sorted(r["wall_s"] for r in recs)
    summ = dict(run_id=a.run_id, cases=len(recs), invalid=sum(not r["valid"] for r in recs),
                timeouts=sum(r["timed_out"] for r in recs), total_n_strict=sum(r["n_strict"] for r in recs),
                total_WA_strict=sum(r["WA_strict"] for r in recs),
                wall_max=walls[-1] if walls else None, wall_mean=sum(walls) / len(walls) if walls else None,
                wall_p95=walls[min(len(walls) - 1, int(0.95 * len(walls)))] if walls else None,
                peak_rss_mb_max=max((r["peak_rss_mb"] for r in recs), default=None))
    (run_dir / "summary.json").write_text(json.dumps(summ, indent=1), encoding="utf-8")
    print(json.dumps(summ))


if __name__ == "__main__":
    main()
