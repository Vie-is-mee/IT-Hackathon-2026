"""Tiến trình con cô lập thực thi solver cho Web Demo (`nesting/web/server.py`).

Giao thức IPC (100% nhị phân UTF-8, tránh đệm dòng Windows):
  - `stdin`: JSON cấu hình `{input, time_limit, workers, engine, input_mode}` (truyền qua TemporaryFile từ parent).
  - `stdout`:
      * `EV <json>\\n`  — từng `ProgressEvent.to_dict()` (cắt gọn <= 4096 byte, flush ngay).
      * `DONE <json>\\n` — hoàn tất: `{solver_seconds, engine_used, workers_used, published_n}`.
      * `ERR <json>\\n`  — lỗi có kiểm soát: `{message}`.
  - `argv[1]`: đường dẫn tệp kết quả output JSON (chưa mở bởi parent; ghi nguyên tử qua `solver.dump`).
"""
import time

T_WORKER_ENTRY = time.monotonic()

import json
import math
import os
import sys
import uuid

WEB_DIR = os.path.dirname(os.path.abspath(__file__))
NEST_DIR = os.path.dirname(WEB_DIR)
if NEST_DIR not in sys.path:
    sys.path.insert(0, NEST_DIR)

# R2-L3: bù phình ký hiệu khoa học (`1e15` -> `1000000000000000.0`, ~4.5x); server đã chặn wire 5 MB / 8 MB
MAX_REQ_BYTES = 25_000_000
MAX_CHECK_REQ_BYTES = 40_000_000
MAX_EV_BYTES = 4096


def _reject_const(c: str):
    raise ValueError(f"non-finite JSON constant: {c}")


def _parse_finite_float(s: str) -> float:
    v = float(s)
    if not math.isfinite(v):
        raise ValueError(f"non-finite float: {s}")
    return v


def _load_json_finite(text: str):
    return json.loads(text, parse_constant=_reject_const, parse_float=_parse_finite_float)


def _emit_line(prefix: bytes, obj: dict) -> None:
    try:
        payload = json.dumps(obj, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii")
        if len(payload) > MAX_EV_BYTES:
            # Rút gọn detail/extra nếu sự kiện quá dài để không bao giờ vượt giới hạn readline của parent
            slim = {
                "kind": str(obj.get("kind", "")),
                "elapsed_s": obj.get("elapsed_s", 0.0),
                "engine": str(obj.get("engine", ""))[:64],
                "n_best": int(obj.get("n_best", 0)),
                "n_try": obj.get("n_try"),
                "w_best_mm": obj.get("w_best_mm"),
                "detail": str(obj.get("detail", ""))[:160],
                "extra": {},
            }
            payload = json.dumps(slim, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii")[:MAX_EV_BYTES]
        sys.stdout.buffer.write(prefix + b" " + payload + b"\n")
        sys.stdout.buffer.flush()
    except BaseException:
        pass


def main() -> int:
    if len(sys.argv) < 2 or not sys.argv[1]:
        _emit_line(b"ERR", {"message": "thiếu đường dẫn tệp kết quả"})
        return 2
    result_path = os.path.abspath(sys.argv[1])
    ckpt_path = f"{result_path}.ckpt.{os.getpid()}.{uuid.uuid4().hex[:8]}"
    ckpt_key = os.urandom(32).hex()

    try:
        raw = sys.stdin.buffer.read(MAX_REQ_BYTES + 1)
        if not raw or len(raw) > MAX_REQ_BYTES:
            _emit_line(b"ERR", {"message": "yêu cầu đầu vào rỗng hoặc vượt giới hạn"})
            return 2

        import validator
        req = _load_json_finite(raw.decode("utf-8"))
        if not isinstance(req, dict):
            _emit_line(b"ERR", {"message": "đầu vào không hợp lệ"})
            return 2

        inp = req.get("input")
        mode = str(req.get("input_mode", "research"))
        if mode not in validator.VALID_INPUT_MODES:
            _emit_line(b"ERR", {"message": "chế độ kiểm định không hợp lệ"})
            return 2
        validator.validate_input(inp, mode=mode)

        time_limit = float(req.get("time_limit", 30.0))
        if not math.isfinite(time_limit) or time_limit < 1.0 or time_limit > 110.0:
            _emit_line(b"ERR", {"message": "thời gian chạy không hợp lệ"})
            return 2

        workers = req.get("workers", None)
        if workers is not None:
            if not validator._is_int(workers) or workers < 1:
                _emit_line(b"ERR", {"message": "số worker không hợp lệ"})
                return 2
            workers = int(workers)

        engine = str(req.get("engine", "auto"))
        if engine not in ("auto", "sparrow", "raster"):
            _emit_line(b"ERR", {"message": "engine không được hỗ trợ"})
            return 2

        import solver
        solver.CFG_OVERRIDE.clear()
        solver.CFG_OVERRIDE.update(solver.DEFAULT_CFG)
        if engine == "sparrow":
            solver.CFG_OVERRIDE["engine"] = "sparrow"
            solver.CFG_OVERRIDE["geo_hybrid"] = False
        elif engine == "raster":
            solver.CFG_OVERRIDE["engine"] = "raster"
            solver.CFG_OVERRIDE["geo_hybrid"] = False
        # "auto" giữ nguyên DEFAULT_CFG (C3.1 sparrow + geo_hybrid=None)

        def _on_progress(ev) -> None:
            try:
                _emit_line(b"EV", ev.to_dict())
            except BaseException:
                pass

        fb = {}
        dump_info = {}
        t_solve0 = time.monotonic()
        startup_s = max(0.0, t_solve0 - T_WORKER_ENTRY)
        # Neo ngân sách giải sau khi nạp xong thư viện để nút demo 5s không bị Windows import nuốt hết,
        # nhưng vẫn kẹp cứng tổng thời gian tiến trình <= 118s; server luôn báo cáo `wall_seconds` thực (gồm cả import).
        eff_limit = min(time_limit, max(0.5, 118.0 - startup_s))
        out = solver.solve(
            inp,
            time_limit=eff_limit,
            verbose=False,
            workers=workers,
            t_start=t_solve0,
            _fallback_box=fb,
            _ckpt_path=ckpt_path,
            _ckpt_key=ckpt_key,
            progress_cb=_on_progress,
        )
        solver_s = max(0.0, time.monotonic() - t_solve0)
        exp_n = solver._safe_count_sets(out)
        dump_dl = max(time.monotonic() + 1.5, t_solve0 + eff_limit - 0.1)
        solver.dump(
            out,
            result_path,
            inp=inp,
            expected_n=exp_n,
            fallback_out=fb.get("out"),
            deadline=dump_dl,
            verified_ckpt=ckpt_path,
            verified_json=fb.get("verified_json"),
            verified_json_n=fb.get("verified_json_n", 0),
            verified_ckpt_key=ckpt_key,
            _result_info=dump_info,
        )
        _emit_line(b"DONE", {
            "solver_seconds": round(solver_s, 3),
            "engine_used": str(fb.get("engine_used") or engine),
            "workers_used": workers,
            "published_n": int(dump_info.get("published_n", 0)),
        })
        return 0
    except Exception as e:
        _emit_line(b"ERR", {"message": f"Lỗi thực thi ({type(e).__name__})"})
        return 1
    finally:
        try:
            if os.path.exists(ckpt_path):
                os.remove(ckpt_path)
        except OSError:
            pass


def main_check() -> int:
    """Chế độ kiểm định cô lập (`--check-worker <result_path>`): chặn DoS O(N^2) in-process của `/api/check` (H2)."""
    if len(sys.argv) < 3 or not sys.argv[2]:
        return 2
    result_path = os.path.abspath(sys.argv[2])
    try:
        raw = sys.stdin.buffer.read(MAX_CHECK_REQ_BYTES + 1)
        if not raw or len(raw) > MAX_CHECK_REQ_BYTES:
            return 2
        req = _load_json_finite(raw.decode("utf-8"))
        if not isinstance(req, dict):
            return 2
        inp = req.get("input")
        out = req.get("output")
        mode = str(req.get("mode", "research"))
        max_pl = int(req.get("max_placements", 20_000))
        max_dv = int(req.get("max_diag_violations", 200))
        import validator
        if mode not in validator.VALID_INPUT_MODES:
            return 2
        spec = validator.validate_input(inp, mode=mode)
        rep = validator.check(
            inp, out, spec=spec, input_mode=mode,
            max_placements=max_pl, include_diagnostics=True,
            max_diag_violations=max_dv,
        )
        # R2-M2: cắt gọn errors/violations/bad_sets nhưng giữ nguyên `error_count` để chk.json không vượt 10 MB
        def _pt(p):
            return [float(p[0]), float(p[1])] if isinstance(p, list) and len(p) == 2 and validator._is_num(p[0]) and validator._is_num(p[1]) else None

        errs = rep.get("errors") if isinstance(rep.get("errors"), list) else []
        viols_in = rep.get("violations") if isinstance(rep.get("violations"), list) else []
        viols_out = []
        for v in viols_in[:max_dv]:
            if not isinstance(v, dict):
                continue
            viols_out.append({
                "kind": str(v.get("kind", ""))[:32],
                "indices": [int(x) for x in v.get("indices", []) if validator._is_int(x)][:8] if isinstance(v.get("indices"), list) else [],
                "set_ids": [str(x)[:64] for x in v.get("set_ids", [])[:16]] if isinstance(v.get("set_ids"), list) else [],
                "piece_ids": [str(x)[:64] for x in v.get("piece_ids", [])[:16]] if isinstance(v.get("piece_ids"), list) else [],
                "gap_mm": float(v["gap_mm"]) if validator._is_num(v.get("gap_mm")) else None,
                "p1": _pt(v.get("p1")),
                "p2": _pt(v.get("p2")),
                "message": str(v.get("message", ""))[:320],
            })
        tp_in = rep.get("tightest_pair")
        tp_out = None
        if isinstance(tp_in, dict):
            tp_out = {
                "indices": [int(x) for x in tp_in.get("indices", []) if validator._is_int(x)][:8] if isinstance(tp_in.get("indices"), list) else [],
                "set_ids": [str(x)[:64] for x in tp_in.get("set_ids", [])[:16]] if isinstance(tp_in.get("set_ids"), list) else [],
                "piece_ids": [str(x)[:64] for x in tp_in.get("piece_ids", [])[:16]] if isinstance(tp_in.get("piece_ids"), list) else [],
                "gap_mm": float(tp_in["gap_mm"]) if validator._is_num(tp_in.get("gap_mm")) else None,
                "p1": _pt(tp_in.get("p1")),
                "p2": _pt(tp_in.get("p2")),
            }
        rep_out = dict(rep)
        rep_out["error_count"] = len(errs)
        rep_out["errors"] = [str(e)[:512] for e in errs[:max_dv]]
        rep_out["violations"] = viols_out
        rep_out["tightest_pair"] = tp_out
        rep_out["bad_sets"] = [str(s)[:64] for s in (rep.get("bad_sets") or [])][:100]
        payload = json.dumps({"rep": rep_out, "warnings": list(spec.get("warnings") or [])[:50]},
                             separators=(",", ":"), allow_nan=False, ensure_ascii=False).encode("utf-8", "replace")
        tmp_p = f"{result_path}.tmp"
        with open(tmp_p, "wb") as f:
            f.write(payload)
            f.flush()
        os.replace(tmp_p, result_path)
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--check-worker":
        raise SystemExit(main_check())
    raise SystemExit(main())
