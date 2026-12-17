"""Harness thực nghiệm Trụ cột 4 (đáp ứng P0.1, P0.3, P1.1, P1.4 của phản biện Codex).

Đặc tính:
  1. Gọi đúng entrypoint thi đấu `python solver.py <inp> <out> --time T --workers W -v [--override JSON]`
     trong môi trường cô lập (`cwd=solver_dir`, ghim `OPENBLAS/OMP/MKL/NUMEXPR_NUM_THREADS=1`,
     `PYTHONPATH` tường minh, không rò rỉ import xuyên thư mục).
  2. Bắt buộc kiểm tra `returncode`, ép `hard_timeout` (mặc định 120 s) và diệt toàn bộ cây tiến trình
     (`os.killpg` trên POSIX, `taskkill /F /T` + `psutil` trên Windows).
  3. Lưu trọn vẹn `logs/<stem>__<arm>.log` (stdout + stderr), `outputs/<stem>__<arm>.json`,
     và bản ghi đầy đủ trong `records.jsonl` (tái chấm độc lập bằng `validator.check(..., input_mode="competition_strict")`).
  4. Cân bằng thứ tự arm không phụ thuộc biên shard:
       - `ablation5` (5 arm): xáo trộn toàn tập theo `--seed`, dùng đúng ngân hàng 10 thứ tự
         (5 dịch vòng + 5 đảo ngược) chỉ số theo chỉ số toàn cục `g_idx` để triệt cả lệch vị trí lẫn hiệu ứng arm đứng trước.
       - `confirm2` (2 arm): đảo `AB/BA` theo chỉ số toàn cục `g_idx % 2`.
       - `workers3` (3 mức worker 2/4/8): đủ 6 hoán vị của `[2, 4, 8]` theo `g_idx % 6`.
  5. `--preflight`: chạy 2 ca nhỏ qua toàn bộ arm (8 s) + thăm dò động `spyrrow.StripPackingConfig`
     & đường dẫn module thực tế cho từng arm (`preflight_cfg.json`) trước khi đốt compute Kaggle.
  6. Khẳng định cứng cuối shard: đúng `len(cases) * len(arms)` cặp `(file, arm)` duy nhất; thiếu bất kỳ
     bản ghi nào sẽ thoát mã lỗi khác 0 (lỗi thực của solver vẫn được giữ lại như quan sát `n_strict=0`).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import itertools
import json
import os
import platform
import random
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import psutil  # type: ignore
except ImportError:
    psutil = None

HERE = Path(__file__).resolve().parent
NEST = HERE.parent
DATA = NEST.parent / "data" / "ITHackathon" / "train"

if str(NEST) not in sys.path:
    sys.path.insert(0, str(NEST))

import validator  # noqa: E402

# 5 arm ablation (P0.3 + P1.1):
#   A0 = Free-rotation Sparrow trong demand-search wrapper chung của Tấc, sep=1.005 mm
#   A1 = + MRR4
#   A2 = + Wall reclaim + concavity cutoff (can thiệp gộp)
#   A3 = + Symmetry dedup + auto geometry dispatch (HEAD trừ SLP)
#   A4 = + Trans-SLP rescue (đúng HEAD DEFAULT_CFG, zero override)
A0_OVERRIDE = {
    "sp_orient": "free",
    "sp_sep": 1.005,
    "sp_wall_reclaim": False,
    "sp_conc": None,
    "sp_sym_dedup": False,
    "sp_slp_rescue": False,
    "geo_hybrid": False,
}
A1_OVERRIDE = {
    "sp_orient": "mrr4",
    "sp_sep": 1.005,
    "sp_wall_reclaim": False,
    "sp_conc": None,
    "sp_sym_dedup": False,
    "sp_slp_rescue": False,
    "geo_hybrid": False,
}
A2_OVERRIDE = {
    "sp_orient": "mrr4",
    "sp_sep": 1.005,
    "sp_wall_reclaim": True,
    "sp_conc": [0.01, 0.01],
    "sp_sym_dedup": False,
    "sp_slp_rescue": False,
    "geo_hybrid": False,
}
A3_OVERRIDE = {"sp_slp_rescue": False}
A4_OVERRIDE: Dict[str, Any] = {}  # zero override -> exact HEAD default

PRESETS: Dict[str, List[Dict[str, Any]]] = {
    "ablation5": [
        {"id": "A0_free", "label": "Free-rotation Sparrow (common wrapper, sep=1.005)", "override": A0_OVERRIDE},
        {"id": "A1_mrr4", "label": "+ MRR4 discrete orientation", "override": A1_OVERRIDE},
        {"id": "A2_wall_conc", "label": "+ Wall reclaim + concavity cutoff", "override": A2_OVERRIDE},
        {"id": "A3_no_slp", "label": "HEAD minus SLP (+ sym_dedup + auto geo)", "override": A3_OVERRIDE},
        {"id": "A4_head", "label": "HEAD default (+ Trans-SLP rescue)", "override": A4_OVERRIDE},
    ],
    "confirm2": [
        {"id": "A0_free", "label": "Free-rotation Sparrow (common wrapper, sep=1.005)", "override": A0_OVERRIDE},
        {"id": "A4_head", "label": "HEAD default (+ Trans-SLP rescue)", "override": A4_OVERRIDE},
    ],
    "workers3": [
        {"id": "w2", "label": "HEAD default, workers=2", "override": A4_OVERRIDE, "workers": 2},
        {"id": "w4", "label": "HEAD default, workers=4", "override": A4_OVERRIDE, "workers": 4},
        {"id": "w8", "label": "HEAD default, workers=8", "override": A4_OVERRIDE, "workers": 8},
    ],
}


def arm_order_for(n_arms: int, g_idx: int) -> List[int]:
    if n_arms == 2:
        return [0, 1] if (g_idx % 2 == 0) else [1, 0]
    if n_arms == 3:
        perms = list(itertools.permutations([0, 1, 2]))
        return list(perms[g_idx % len(perms)])
    # Ngân hàng 2*n_arms: n_arms dịch vòng + n_arms đảo ngược (cân bằng vị trí & triệt hiệu ứng arm liền trước)
    base = list(range(n_arms))
    bank = [base[i:] + base[:i] for i in range(n_arms)]
    bank += [list(reversed(seq)) for seq in bank]
    return bank[g_idx % len(bank)]


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def clean_env(solver_dir: Path, extra_pp: str = "") -> Dict[str, str]:
    env = dict(os.environ)
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        env[k] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    parts = [str(solver_dir.resolve())]
    if extra_pp:
        for tok in extra_pp.split(os.pathsep):
            if tok and tok not in parts:
                parts.append(tok)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def kill_tree(proc: subprocess.Popen) -> None:
    if os.name != "nt":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    else:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5.0, check=False,
            )
        except Exception:
            pass
    if psutil is not None:
        try:
            pp = psutil.Process(proc.pid)
            kids = pp.children(recursive=True)
            for k in kids + [pp]:
                try:
                    k.kill()
                except psutil.Error:
                    pass
            psutil.wait_procs(kids + [pp], timeout=3.0)
        except psutil.Error:
            pass
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5.0)
    except Exception:
        pass


def parse_log_telemetry(log_text: str) -> Dict[str, Any]:
    sp_log: Optional[dict] = None
    sp_skip: Optional[dict] = None
    geo_hits: List[str] = []
    for ln in log_text.splitlines():
        if ln.startswith("sparrow="):
            try:
                sp_log = json.loads(ln[len("sparrow="):])
            except Exception:
                pass
        elif ln.startswith("sparrow_skip="):
            try:
                sp_skip = json.loads(ln[len("sparrow_skip="):])
            except Exception:
                pass
        elif "geometric:" in ln:
            geo_hits.append(ln.strip()[:200])

    trace = (sp_log or {}).get("trace") if isinstance(sp_log, dict) else None
    slp_events = [t for t in (trace or []) if isinstance(t, list) and len(t) >= 4 and str(t[3]).startswith("slp_rescue")]
    slp_attempted = len(slp_events) > 0
    slp_rescued = any(str(t[3]) == "slp_rescue_ok" for t in slp_events)
    slp_status = str(slp_events[-1][3]) if slp_events else ""
    slp_delta_n = 1 if slp_rescued else 0

    raster_fb = (sp_skip is not None) or (sp_log is None and "raster" in log_text.lower())
    return {
        "has_sparrow_log": sp_log is not None,
        "sparrow_skip": sp_skip is not None,
        "sparrow_skip_reason": (sp_skip or {}).get("skip") or (sp_skip or {}).get("error") if isinstance(sp_skip, dict) else None,
        "sparrow_t": (sp_log or {}).get("t") if isinstance(sp_log, dict) else None,
        "raster_fallback": bool(raster_fb),
        "geo_hits": geo_hits[:5],
        "slp_attempted": slp_attempted,
        "slp_rescued": slp_rescued,
        "slp_status": slp_status,
        "slp_delta_n": slp_delta_n,
        "slp_events": slp_events[-4:],
        "sparrow_best_n": (sp_log or {}).get("best") or (sp_log or {}).get("n") if isinstance(sp_log, dict) else None,
    }


def run_one(
    solver_dir: Path,
    inp_path: Path,
    out_path: Path,
    log_path: Path,
    time_budget: float,
    workers: int,
    override: Dict[str, Any],
    hard_timeout: float,
    extra_pp: str,
) -> Dict[str, Any]:
    cmd = [sys.executable, "-u", "solver.py", str(inp_path), str(out_path), "--time", str(time_budget), "--workers", str(workers), "-v"]
    if override:
        cmd += ["--override", json.dumps(override, separators=(",", ":"))]
    env = clean_env(solver_dir, extra_pp=extra_pp)
    if out_path.exists():
        out_path.unlink()

    pkw: Dict[str, Any] = dict(cwd=str(solver_dir), env=env, stdin=subprocess.DEVNULL)
    if os.name == "nt":
        pkw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    else:
        pkw["start_new_session"] = True

    t0 = time.monotonic()
    timed_out = False
    peak_rss = 0
    with open(log_path, "wb") as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, **pkw)
        pp = psutil.Process(proc.pid) if psutil is not None else None
        try:
            while proc.poll() is None:
                if time.monotonic() - t0 > hard_timeout:
                    timed_out = True
                    kill_tree(proc)
                    break
                if pp is not None:
                    try:
                        rss = sum(x.memory_info().rss for x in [pp] + pp.children(recursive=True))
                        if rss > peak_rss:
                            peak_rss = rss
                    except psutil.Error:
                        pass
                time.sleep(0.1)
            rc = proc.wait(timeout=5.0)
        finally:
            if proc.poll() is None:
                kill_tree(proc)
    wall_s = time.monotonic() - t0
    return {
        "rc": int(rc) if rc is not None else -9,
        "wall_s": round(wall_s, 4),
        "timed_out": bool(timed_out),
        "peak_rss_mb": round(peak_rss / (1024 * 1024), 2),
        "cmd": cmd,
    }


def probe_effective_spyrrow_cfg(solver_dir: Path, arms: List[Dict[str, Any]], extra_pp: str) -> Dict[str, Any]:
    """P0.3: ghi nhận động tham số `spyrrow.StripPackingConfig` và đường dẫn module thực tế cho từng arm."""
    probe_code = r'''
import json, os, sys
import spyrrow, solver, sparrow_engine, validator
ov = json.loads(sys.argv[1])
w = int(sys.argv[2])
solver.CFG_OVERRIDE.clear()
solver.CFG_OVERRIDE.update(solver.DEFAULT_CFG)
solver.CFG_OVERRIDE.update(ov)
ladder_calls = []
orig_ladder = sparrow_engine.ladder
def _wrap_ladder(*a, **kw):
    # Lưu đúng tham số được solver truyền xuống sparrow_engine.ladder
    ladder_calls.append({
        "pos_args": [repr(x)[:120] for x in a[1:]],
        "kw_keys": sorted(kw.keys()),
        "workers": kw.get("workers"),
        "orient": a[3] if len(a) > 3 else kw.get("orient"),
        "sep": a[2] if len(a) > 2 else kw.get("sep"),
        "opts": repr(kw.get("opts")),
    })
    return orig_ladder(*a, **kw)
sparrow_engine.ladder = _wrap_ladder
inp = {"L": 6000, "W": 1500, "pieces": [
    {"id": "A", "quantity": 1, "vertices": [[0,0],[400,0],[420,250],[100,300],[0,200]]},
    {"id": "B", "quantity": 1, "vertices": [[0,0],[300,0],[300,200],[0,200]]},
]}
fb = {}
out = solver.solve(inp, time_limit=8.0, workers=w, verbose=False, _fallback_box=fb)
print(json.dumps({
    "solver_file": os.path.abspath(solver.__file__),
    "sparrow_engine_file": os.path.abspath(sparrow_engine.__file__),
    "validator_file": os.path.abspath(validator.__file__),
    "spyrrow_file": os.path.abspath(spyrrow.__file__),
    "spyrrow_version": getattr(spyrrow, "__version__", "unknown"),
    "effective_cfg_override": solver.CFG_OVERRIDE,
    "ladder_calls": ladder_calls,
    "engine_used": fb.get("engine_used"),
    "n_placed_sets": solver._safe_count_sets(out),
}))
'''
    env = clean_env(solver_dir, extra_pp=extra_pp)
    out = {}
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
        tf.write(probe_code)
        tf_path = tf.name
    try:
        for arm in arms:
            w = int(arm.get("workers", 2))
            r = subprocess.run(
                [sys.executable, tf_path, json.dumps(arm["override"]), str(w)],
                cwd=str(solver_dir), env=env, capture_output=True, text=True, timeout=30.0,
            )
            if r.returncode != 0:
                raise RuntimeError(f"Preflight probe failed for {arm['id']}: rc={r.returncode}\n{r.stderr[-1000:]}")
            lines = [ln for ln in r.stdout.splitlines() if ln.strip().startswith("{")]
            if not lines:
                raise RuntimeError(f"Preflight probe missing JSON for {arm['id']}: {r.stdout[-500:]}\n{r.stderr[-500:]}")
            out[arm["id"]] = json.loads(lines[-1])
    finally:
        try:
            os.remove(tf_path)
        except OSError:
            pass
    return out


def validate_record_strict(inp_obj: dict, out_path: Path, over_time: bool) -> Dict[str, Any]:
    L, W = float(inp_obj["L"]), float(inp_obj["W"])
    plate = L * W
    spec = validator.validate_input(inp_obj, mode="competition_strict")
    ub = int(validator.upper_bound(spec))
    set_area = float(spec["set_area"])
    if not out_path.is_file():
        return {
            "valid": False, "n_raw": 0, "n_strict": 0,
            "WA_raw": plate, "WA_strict": plate,
            "util_strict": 0.0, "upper_bound": ub, "set_area": set_area,
            "n_errors": 1, "errors": ["missing_output_file"], "validate_s": 0.0,
        }
    t0 = time.monotonic()
    try:
        out_obj = validator.load_json_strict(out_path.read_text(encoding="utf-8"))
        rep = validator.check(inp_obj, out_obj, spec=spec, input_mode="competition_strict", include_diagnostics=False)
    except Exception as e:
        return {
            "valid": False, "n_raw": 0, "n_strict": 0,
            "WA_raw": plate, "WA_strict": plate,
            "util_strict": 0.0, "upper_bound": ub, "set_area": set_area,
            "n_errors": 1, "errors": [f"parse_or_check_error:{type(e).__name__}"],
            "validate_s": round(time.monotonic() - t0, 4),
        }
    vs = round(time.monotonic() - t0, 4)
    geom_valid = bool(rep.get("valid", False))
    n_raw = int(rep.get("n_raw", 0))
    wa_raw = float(rep.get("WA_raw", plate))
    if geom_valid and not over_time:
        n_strict = int(rep.get("n_strict", 0))
        wa_strict = float(rep.get("WA_strict", plate))
        util_strict = float(rep.get("utilization_strict", 0.0))
        valid = True
    else:
        n_strict = 0
        wa_strict = plate
        util_strict = 0.0
        valid = False
    errs = list(rep.get("errors") or [])[:5]
    if over_time and "hard_timeout" not in errs:
        errs.append("hard_timeout")
    return {
        "valid": valid,
        "geom_valid": geom_valid,
        "n_raw": n_raw,
        "n_strict": n_strict,
        "WA_raw": wa_raw,
        "WA_strict": wa_strict,
        "util_strict": round(util_strict, 6),
        "upper_bound": ub,
        "set_area": set_area,
        "n_errors": len(rep.get("errors") or []) + (1 if over_time else 0),
        "errors": errs,
        "validate_s": vs,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", choices=sorted(PRESETS.keys()), required=True)
    ap.add_argument("--split", required=True, help="Tên split trong splits.json (vd. ablation60, holdout4, legacy20)")
    ap.add_argument("--slice", default="", help="Đoạn chỉ số toàn cục sau khi xáo trộn (vd. 0:8)")
    ap.add_argument("--time", type=float, default=100.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--hard-timeout", type=float, default=120.0)
    ap.add_argument("--seed", type=int, default=20261217)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--solver-dir", default=str(NEST))
    ap.add_argument("--data-dir", default=str(DATA))
    ap.add_argument("--extra-pythonpath", default="")
    ap.add_argument("--preflight", action="store_true", help="Chạy kiểm tra tiền bay trên 2 ca nhỏ (8s) + chụp config động")
    ap.add_argument("--preflight-time", type=float, default=8.0)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    solver_dir = Path(args.solver_dir).resolve()
    data_dir = Path(args.data_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    (out_dir / "outputs").mkdir(parents=True, exist_ok=True)
    (out_dir / "logs").mkdir(parents=True, exist_ok=True)

    arms = PRESETS[args.preset]
    sp = json.loads((HERE / "splits.json").read_text(encoding="utf-8"))
    all_files = list(sp[args.split])
    # Xáo trộn tất định toàn tập trước khi chia shard để không có lệch thứ tự theo chỉ số tệp
    rng = random.Random(args.seed)
    indexed = list(enumerate(all_files))
    rng.shuffle(indexed)
    # Lưu ý: g_idx là vị trí trong dãy ĐÃ xáo trộn (0..N-1) để cân bằng AB/BA & 10-order xuyên shard
    ordered = [(g_idx, fn) for g_idx, (_, fn) in enumerate(indexed)]

    if args.slice:
        a, b = (int(x) for x in args.slice.split(":"))
        selected = ordered[a:b]
    else:
        selected = ordered

    if args.preflight:
        selected = selected[:2]
        t_budget = args.preflight_time
        probe = probe_effective_spyrrow_cfg(solver_dir, arms, args.extra_pythonpath)
        (out_dir / "preflight_cfg.json").write_text(json.dumps(probe, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[PREFLIGHT] Probed {len(probe)} arms OK -> preflight_cfg.json", flush=True)
    else:
        t_budget = args.time

    # Ghi manifest môi trường & SHA-256 nguồn
    env_info: Dict[str, Any] = {
        "python": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "ram_gb": round(psutil.virtual_memory().total / (1024 ** 3), 2) if psutil is not None else None,
    }
    for mod in ("numpy", "scipy", "shapely"):
        try:
            m = importlib.import_module(mod)
            env_info[mod] = getattr(m, "__version__", "unknown")
            if mod == "shapely":
                env_info["geos"] = getattr(m, "geos_version_string", "unknown")
        except Exception:
            env_info[mod] = None

    src_sha = {p.name: sha256_file(p) for p in sorted(solver_dir.glob("*.py"))}
    manifest = {
        "preset": args.preset,
        "split": args.split,
        "slice": args.slice or f"0:{len(ordered)}",
        "seed": args.seed,
        "time": t_budget,
        "default_workers": args.workers,
        "hard_timeout": args.hard_timeout,
        "preflight": bool(args.preflight),
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "solver_dir": str(solver_dir),
        "solver_src_sha256": src_sha,
        "arms": arms,
        "selected": selected,
        "env": env_info,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    rec_path = out_dir / "records.jsonl"
    done_keys = set()
    if rec_path.exists() and args.force:
        rec_path.unlink()
    elif rec_path.exists():
        for ln in rec_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                done_keys.add((r["file"], r["arm"]))

    for g_idx, fname in selected:
        inp_path = data_dir / fname
        if not inp_path.is_file():
            raise FileNotFoundError(f"Thiếu tệp đề: {inp_path}")
        inp_sha = sha256_file(inp_path)
        inp_obj = validator.load_json_strict(inp_path.read_text(encoding="utf-8"))
        stem = inp_path.stem
        order = arm_order_for(len(arms), g_idx)
        for pos, a_idx in enumerate(order):
            arm = arms[a_idx]
            aid = arm["id"]
            if (fname, aid) in done_keys:
                continue
            w = int(arm.get("workers", args.workers))
            out_p = out_dir / "outputs" / f"{stem}__{aid}.json"
            log_p = out_dir / "logs" / f"{stem}__{aid}.log"
            run_info = run_one(
                solver_dir, inp_path, out_p, log_p,
                t_budget, w, arm["override"], args.hard_timeout, args.extra_pythonpath,
            )
            over_time = bool(run_info["timed_out"] or run_info["wall_s"] > args.hard_timeout)
            sc = validate_record_strict(inp_obj, out_p, over_time=over_time)
            log_txt = log_p.read_text(encoding="utf-8", errors="replace") if log_p.is_file() else ""
            tele = parse_log_telemetry(log_txt)
            # Xác định breakdown 4 lớp (P0.4)
            if over_time:
                outcome = "timeout"
            elif not sc["valid"]:
                outcome = "invalid"
            elif sc["n_strict"] > 0:
                outcome = "valid_pos"
            else:
                outcome = "valid_zero"
            rec = {
                "file": fname,
                "g_idx": g_idx,
                "arm": aid,
                "arm_pos": pos,
                "arm_order": [arms[i]["id"] for i in order],
                "workers": w,
                "time_budget": t_budget,
                "input_sha256": inp_sha,
                "output_sha256": sha256_file(out_p) if out_p.is_file() else None,
                "rc": run_info["rc"],
                "wall_s": run_info["wall_s"],
                "timed_out": over_time,
                "peak_rss_mb": run_info["peak_rss_mb"],
                "outcome": outcome,
                **sc,
                **tele,
            }
            with open(rec_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            done_keys.add((fname, aid))
            print(
                f"[g={g_idx:03d} p={pos}] {fname} {aid:12s} w={w} n={sc['n_strict']:2d}/{sc['upper_bound']:2d} "
                f"{outcome:10s} wall={run_info['wall_s']:6.2f}s rss={run_info['peak_rss_mb']:5.0f}MB "
                f"rc={run_info['rc']} slp={tele['slp_status'] or '-'} fb={int(tele['raster_fallback'])}",
                flush=True,
            )

    # Khẳng định cứng cuối shard (P0.1)
    expected_keys = {(fn, arm["id"]) for _, fn in selected for arm in arms}
    seen_keys = []
    if rec_path.is_file():
        for ln in rec_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                r = json.loads(ln)
                seen_keys.append((r["file"], r["arm"]))
    if len(seen_keys) != len(set(seen_keys)):
        raise RuntimeError(f"Phát hiện bản ghi trùng lặp trong {rec_path}: {len(seen_keys)} != {len(set(seen_keys))}")
    missing = expected_keys - set(seen_keys)
    extra = set(seen_keys) - expected_keys
    if missing or extra:
        raise RuntimeError(f"Thiếu/thừa bản ghi: missing={len(missing)}, extra={len(extra)}")

    print(f"DONE OK: {len(seen_keys)}/{len(expected_keys)} unique (file, arm) observations -> {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
