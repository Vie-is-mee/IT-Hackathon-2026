"""Kiểm thử nhanh sau cài đặt (offline smoke test):
- Xác nhận phiên bản Python và các gói thư viện lõi (NumPy, SciPy, Shapely/GEOS, spyrrow).
- Chạy giải thử 1 bài toán nhỏ qua CLI `solver.py` (không phụ thuộc thư mục `../data/`).
- Báo rõ engine thực tế đã chạy (`sparrow` C3.1 hay `raster` C1 fallback) và kiểm định strict bằng `validator.py`.

Cách chạy:
    python scripts/smoke_check.py                     # chấp nhận cả C3.1 hoặc C1 fallback
    python scripts/smoke_check.py --require-sparrow   # yêu cầu bắt buộc chạy được engine C3.1 (spyrrow)
    python scripts/smoke_check.py --force-c1          # diễn tập rõ ràng đường dự phòng thuần Python C1
"""
import argparse
import json
import math
import pathlib
import subprocess
import sys
import tempfile
import time

NEST_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(NEST_DIR) not in sys.path:
    sys.path.insert(0, str(NEST_DIR))


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def main():
    _configure_stdio()
    ap = argparse.ArgumentParser(description="Smoke test cài đặt & vận hành offline của solver Tấc")
    ap.add_argument("--require-sparrow", action="store_true", help="Fail nếu không import/chạy được engine spyrrow")
    ap.add_argument("--force-c1", action="store_true", help="Ép chạy đường dự phòng thuần Python C1 (--override engine=raster)")
    ap.add_argument("--time", type=float, default=15.0, help="Ngân sách thời gian chạy thử (giây, mặc định 15.0)")
    args = ap.parse_args()

    if args.require_sparrow and args.force_c1:
        print("FAIL: không thể bật đồng thời --require-sparrow và --force-c1", file=sys.stderr)
        return 2
    if not math.isfinite(args.time) or not (0.0 < args.time <= 600.0):
        print(f"FAIL: --time phải nằm trong khoảng (0, 600] giây (nhận {args.time!r})", file=sys.stderr)
        return 2

    print(f"Python:  {sys.version.split()[0]} ({sys.executable})")
    if sys.version_info < (3, 10):
        print("FAIL: yêu cầu Python >= 3.10", file=sys.stderr)
        return 1

    try:
        import numpy
        import scipy
        import shapely
    except Exception as e:
        print(f"FAIL: thiếu thư viện lõi (cài bằng `pip install -r requirements-base.txt`): {e}", file=sys.stderr)
        return 1

    print(f"NumPy:   {numpy.__version__}")
    print(f"SciPy:   {scipy.__version__}")
    print(f"Shapely: {shapely.__version__} (GEOS {shapely.geos_version_string})")

    try:
        import spyrrow
        print(f"spyrrow: {spyrrow.__version__} (engine C3.1 sẵn sàng)")
    except Exception as e:
        print(f"spyrrow: KHÔNG CÓ ({type(e).__name__}: {e}) -> sẽ dùng fallback C1")
        if args.require_sparrow:
            print("FAIL: --require-sparrow được bật nhưng không import được spyrrow", file=sys.stderr)
            return 1

    try:
        import validator
    except Exception as e:
        print(f"FAIL: không thể import validator.py: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    # Bài toán kiểm thử tự chứa (không phụ thuộc thư mục data/)
    sample_inp = {
        "L": 6000,
        "W": 1500,
        "pieces": [
            {"id": "RECT_A", "quantity": 2, "vertices": [[0, 0], [400, 0], [400, 250], [0, 250]]},
            {"id": "L_SHAPE", "quantity": 1, "vertices": [[0, 0], [320, 0], [320, 110], [130, 110], [130, 280], [0, 280]]},
        ],
    }

    with tempfile.TemporaryDirectory(prefix="nest_smoke_") as td:
        in_p = pathlib.Path(td) / "smoke_in.json"
        out_p = pathlib.Path(td) / "smoke_out.json"
        in_p.write_text(json.dumps(sample_inp), encoding="utf-8")

        cmd = [
            sys.executable, str(NEST_DIR / "solver.py"),
            str(in_p), str(out_p),
            "--time", str(float(args.time)),
            "--workers", "2",
            "-v",
        ]
        if args.force_c1:
            cmd.extend(["--override", json.dumps({"engine": "raster"})])

        t0 = time.monotonic()
        try:
            r = subprocess.run(
                cmd, cwd=str(NEST_DIR), capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=max(35.0, float(args.time) + 30.0),
            )
        except subprocess.TimeoutExpired:
            print(f"FAIL: solver.py quá hạn timeout smoke test (>{max(35.0, float(args.time) + 30.0):.0f}s)", file=sys.stderr)
            return 1
        except OSError as e:
            print(f"FAIL: không thể khởi chạy solver.py: {type(e).__name__}: {e}", file=sys.stderr)
            return 1

        wall = time.monotonic() - t0
        if r.returncode != 0:
            print(f"FAIL: solver.py thoát rc={r.returncode}\nSTDERR:\n{r.stderr[-1500:]}", file=sys.stderr)
            return 1
        if not out_p.is_file():
            print("FAIL: không thấy file output", file=sys.stderr)
            return 1

        try:
            out_obj = validator.load_json_strict(out_p.read_text(encoding="utf-8"))
            rep = validator.check(sample_inp, out_obj)
        except Exception as e:
            print(f"FAIL: lỗi đọc/kiểm định file output: {type(e).__name__}: {e}", file=sys.stderr)
            return 1

        stderr_lines = r.stderr.splitlines()
        used_sparrow = any(ln.startswith("sparrow=") for ln in stderr_lines)
        used_c1 = any(ln.startswith("diag=") or ln.startswith("n=") for ln in stderr_lines)
        if used_sparrow:
            engine_label = "sparrow (C3.1)"
        elif used_c1:
            engine_label = "raster (C1 fallback)"
        else:
            engine_label = "không xác định (không thấy log engine trong stderr)"

        print(f"Engine thực tế: {engine_label}")
        print(f"Kết quả:        valid={rep['valid']} n_strict={rep['n_strict']} WA_strict={rep['WA_strict']:,.1f} mm^2 wall={wall:.2f}s")

        if not rep["valid"] or rep["n_strict"] < 1:
            print(f"FAIL: lời giải không đạt chuẩn strict hoặc n_strict < 1: errors={rep['errors'][:5]}", file=sys.stderr)
            return 1
        if args.require_sparrow and not used_sparrow:
            print("FAIL: --require-sparrow được bật nhưng solver không chạy bằng sparrow!", file=sys.stderr)
            return 1
        if args.force_c1 and used_sparrow:
            print("FAIL: --force-c1 được bật nhưng solver vẫn chạy sparrow!", file=sys.stderr)
            return 1
        if not used_sparrow and not used_c1:
            print("FAIL: không xác nhận được dấu hiệu engine trong log stderr!", file=sys.stderr)
            return 1

    print("SMOKE CHECK PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
