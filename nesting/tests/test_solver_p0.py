"""P0 §3.4–3.5: deadline cứng, incumbent không mất khi worker lỗi/treo, xuất file đã kiểm.

Các test này chạy solver thật (subprocess), mất khoảng 1–2 phút. Bỏ qua bằng: pytest -m "not slow".
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import solver
from validator import check, load_json_strict

NEST = Path(__file__).resolve().parents[1]
DATA = NEST.parent / "data" / "ITHackathon" / "train"
MIXED = {"L": 6000, "W": 1500, "pieces": [
    {"id": "R", "quantity": 2, "vertices": [[0, 0], [300, 0], [300, 200], [0, 200]]},
    {"id": "L", "quantity": 1, "vertices": [[0, 0], [250, 0], [250, 60], [60, 60], [60, 220], [0, 220]]},
    {"id": "C1", "quantity": 1, "radius": 120},
    {"id": "C2", "quantity": 2, "radius": 15},
]}
TINY = {"L": 6000, "W": 1500, "pieces": [{"id": "c", "quantity": 40, "radius": 1}]}  # cận trên ~ 70 nghìn bộ


TINY_POLY = {"L": 6000, "W": 1500, "pieces": [  # đa giác nhỏ, số lượng lớn: đi đúng đường run_inc (không phải tròn)
    {"id": "s", "quantity": 30, "vertices": [[0, 0], [6, 0], [6, 4], [0, 4]]},
    {"id": "t", "quantity": 10, "vertices": [[0, 0], [8, 0], [0, 5]]},
]}


def run_cli(tmp_path, inp, budget, workers=2, env_extra=None, override=None):
    ip, op = tmp_path / "in.json", tmp_path / "out.json"
    ip.write_text(json.dumps(inp))
    env = dict(os.environ, **(env_extra or {}))
    t = time.monotonic()
    r = subprocess.run([sys.executable, "solver.py", str(ip), str(op), "--time", str(budget),
                        "--workers", str(workers), "-v"] + (["--override", override] if override else []), cwd=NEST, env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=budget + 60)
    wall = time.monotonic() - t
    assert r.returncode == 0, r.stderr[-2000:]
    out = load_json_strict(op.read_text(encoding="utf-8"))
    return out, wall, r.stderr


def test_select_valid_skips_invalid_candidate():
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]}
    bad = {"placements": [{"set_id": 1, "piece_id": "C", "center": [5, 5]},
                          {"set_id": 2, "piece_id": "C", "center": [12, 5]}]}  # chồng nhau
    good = {"placements": [{"set_id": 1, "piece_id": "C", "center": [5, 5]}]}
    out, rep = solver.select_valid(inp, [(2, -20.0, bad, {}), (1, -10.0, good, {})])
    assert out is good and rep["valid"]


def test_select_valid_repairs_by_dropping_bad_sets():
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]}
    bad = {"placements": [{"set_id": 1, "piece_id": "C", "center": [5, 5]},
                          {"set_id": 2, "piece_id": "C", "center": [12, 5]},
                          {"set_id": 3, "piece_id": "C", "center": [100, 5]}]}
    out, rep = solver.select_valid(inp, [(3, -100.0, bad, {})])
    assert rep["valid"] and rep["n_strict"] == 1


def test_select_valid_empty_fallback():
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]}
    out, rep = solver.select_valid(inp, [])
    assert out == {"placements": []} and rep["valid"]


def test_dump_rejects_nan(tmp_path):
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]}
    p = tmp_path / "o.json"
    solver.dump({"placements": [{"set_id": 1, "piece_id": "C", "center": [float("nan"), 5.0]}]}, p, inp)
    assert load_json_strict(p.read_text()) == {"placements": []}


@pytest.mark.slow
def test_cli_mixed_circles_valid_and_on_time(tmp_path):
    out, wall, err = run_cli(tmp_path, MIXED, 20)
    rep = check(MIXED, out)
    assert rep["valid"] and rep["n_strict"] >= 10, (rep["n_strict"], err[-500:])
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
def test_cli_tiny_pieces_bounded(tmp_path):
    out, wall, err = run_cli(tmp_path, TINY, 12)
    assert check(TINY, out)["valid"]
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
def test_cli_worker_crash_keeps_other_worker(tmp_path):
    out, wall, err = run_cli(tmp_path, MIXED, 20, env_extra={"NEST_FAULT": "crash:0"},
                             override='{"engine": "raster"}')
    rep = check(MIXED, out)
    assert rep["valid"] and rep["n_strict"] >= 1 and "worker 0" in err
    assert wall < 20 + 2.0


@pytest.mark.slow
def test_cli_worker_hang_hard_stop_keeps_checkpoint(tmp_path):
    out, wall, err = run_cli(tmp_path, MIXED, 20, env_extra={"NEST_FAULT": "hang:1"},
                             override='{"engine": "raster"}')
    assert check(MIXED, out)["valid"] and check(MIXED, out)["n_strict"] >= 1
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
def test_cli_real_input_short_budget(tmp_path):
    inp = load_json_strict((DATA / "set_000150.json").read_text(encoding="utf-8"))
    out, wall, err = run_cli(tmp_path, inp, 10)
    assert check(inp, out)["valid"]
    assert wall < 10 + 2.0, wall


@pytest.mark.slow
def test_cli_slow_config_still_returns_sets(tmp_path):
    """E02a: extra góc làm một lượt greedy dài hơn cả ngân sách -> B0-fixed bản 26e6f93 trả n = 0.
    Sau sửa: kiểm deadline trong vòng quét + checkpoint mỗi lượt => phải có bộ và không vượt giờ."""
    inp = load_json_strict((DATA / "set_000950.json").read_text(encoding="utf-8"))
    ip, op = tmp_path / "in.json", tmp_path / "out.json"
    ip.write_text(json.dumps(inp))
    t = time.monotonic()
    r = subprocess.run([sys.executable, "solver.py", str(ip), str(op), "--time", "20", "--workers", "2",
                        "--override", '{"engine": "raster", "extra": 12}'], cwd=NEST, capture_output=True, text=True, timeout=80)
    wall = time.monotonic() - t
    assert r.returncode == 0
    rep = check(inp, load_json_strict(op.read_text(encoding="utf-8")))
    assert rep["valid"] and rep["n_strict"] >= 1, r.stderr[-500:]
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
def test_cli_inc_rr_many_small_pieces_bounded(tmp_path):
    """Đường inc+rr với nhiều mảnh nhỏ phải hợp lệ, có bộ và đúng giờ. Lưu ý: lỗi O(n²) cũ của run_inc (dựng lại mảng bbox
    mỗi lần trượt; synth tiny @100 s: n = 0, wall ngoài 113 s) chỉ lộ sau ~60 s nên test 20 s này KHÔNG tái hiện được nó —
    đã kiểm thủ công (sau sửa: n = 280, wall 99 s), xem docs/05 E12."""
    out, wall, err = run_cli(tmp_path, TINY_POLY, 20, override='{"engine": "raster", "inc": true, "rr": true}')
    rep = check(TINY_POLY, out)
    assert rep["valid"] and rep["n_strict"] >= 1, (rep["n_strict"], err[-500:])
    assert wall < 20 + 2.0, wall


def _has_spyrrow():
    try:
        import spyrrow  # noqa: F401
        return True
    except ImportError:
        return False


@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow (engine sparrow, E15)")
def test_cli_sparrow_engine_valid_on_real_case(tmp_path):
    """E15/C2: cấu hình mặc định (sparrow C2) qua CLI không cần --override phải hợp lệ strict, có bộ, đúng giờ."""
    inp = json.loads((DATA / "set_000300.json").read_text())
    out, wall, err = run_cli(tmp_path, inp, 20)
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 15, (rep["n_strict"], err[-800:])
    assert "sparrow=" in err, err[-800:]
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
def test_cli_fallback_to_c1_when_spyrrow_missing(tmp_path):
    """Nếu máy chấm không cài spyrrow (ImportError), cấu hình mặc định C2 phải tự rơi sạch về C1 đúng giờ."""
    # Gỡ đường dẫn chứa spyrrow khỏi PYTHONPATH và chèn stub spyrrow.py lỗi ImportError ở tmp_path
    (tmp_path / "spyrrow.py").write_text("raise ImportError('simulated missing spyrrow')\n", encoding="utf-8")
    env_py = str(tmp_path) + os.pathsep + os.environ.get("PYTHONPATH", "")
    out, wall, err = run_cli(tmp_path, MIXED, 20, env_extra={"PYTHONPATH": env_py})
    rep = check(MIXED, out)
    assert rep["valid"] and rep["n_strict"] >= 10, (rep["n_strict"], err[-800:])
    assert wall < 20 + 2.0, wall


def test_cli_sparrow_engine_falls_back_when_too_many_items(tmp_path):
    """E15: quá nhiều mảnh (vượt MAX_ITEMS) hoặc thiếu spyrrow => solver dùng đường cũ, vẫn hợp lệ."""
    out, wall, err = run_cli(tmp_path, TINY_POLY, 15, override='{"engine": "sparrow"}')
    rep = check(TINY_POLY, out)
    assert rep["valid"] and rep["n_strict"] >= 1, (rep["n_strict"], err[-800:])
    assert wall < 15 + 2.0, wall
