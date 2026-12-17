"""Red-team & hardening tests cho sparrow_engine.py (E18):
  - Bẫy mật độ thấp (max feasible n < start_frac * UB): phải tự lùi tìm lo >= 1, không đốt hết giờ rồi trả n=0.
  - Bẫy overshoot (nhảy vượt quá n_opt): phải thu hẹp khung (lo, jump_ceiling) về đúng n_opt, không mất khoảng giữa.
  - Hình tròn sát biên r=750 trên W=1500: phát hiện tức thì (< 1s) và fallback sạch sang C1 (>= 3 bộ hợp lệ).
  - Mảnh chỉ lọt ở góc chéo 45° (MRR tại 0/90° cao 1530 > W=1500): orientations() tự mở sang free và xếp hợp lệ.
  - Đa giác có đỉnh thẳng hàng, tọa độ gốc lệch lớn (+1e6, -2e6), hỗn hợp tròn + đa giác lõm.
  - Sai số f32 sát mép trong build_output: dịch cứng bảo toàn khoảng cách và qua validator strict.
  - Mảnh bất khả thi / ub=0: trả rỗng hợp lệ nhanh gọn.
  - Lộ trình 2 pha warm-start (ws_free + ws_exact): qua CLI hợp lệ strict và đúng giờ.
"""
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import sparrow_engine
from validator import check, load_json_strict

NEST = Path(__file__).resolve().parents[1]
DATA = NEST.parent / "data" / "ITHackathon" / "train"


def _has_spyrrow():
    try:
        import spyrrow  # noqa: F401
        return True
    except ImportError:
        return False


def _beveled_oblique_only():
    """Hình lục giác cắt góc từ vuông 1530x1530:
    - Ở 0°/90° (chính là MRR, diện tích hộp bao 2,34M): cao 1530 > W=1500 -> KHÔNG LỌT.
    - Ở 45°: rộng ~2050, cao ~1442 < 1500 (diện tích hộp bao ~2,96M > 2,34M) -> LỌT!"""
    # Giao của |x| <= 765, |y| <= 765 và |x - y| <= 1020
    # Đỉnh CCW:
    return [
        [-255.0, -765.0],
        [765.0, -765.0],
        [765.0, 255.0],
        [255.0, 765.0],
        [-765.0, 765.0],
        [-765.0, -255.0],
    ]


def _run_cli(tmp_path, inp, budget, override, workers=2):
    ip, op = tmp_path / "in.json", tmp_path / "out.json"
    ip.write_text(json.dumps(inp), encoding="utf-8")
    t = time.monotonic()
    r = subprocess.run(
        [sys.executable, "solver.py", str(ip), str(op), "--time", str(budget),
         "--workers", str(workers), "-v", "--override", json.dumps(override)],
        cwd=NEST, capture_output=True, text=True, encoding="utf-8", timeout=budget + 60,
    )
    wall = time.monotonic() - t
    assert r.returncode == 0, r.stderr[-2000:]
    out = load_json_strict(op.read_text(encoding="utf-8"))
    return out, wall, r.stderr


# ---------- Unit tests nhanh (không cần spyrrow) ----------

def test_orientations_auto_free_for_oblique_only_piece():
    p = {"id": "obl", "quantity": 1, "vertices": _beveled_oblique_only()}
    # Không truyền L, W -> trả 4 góc MRR (0, 90, 180, 270)
    angs = sparrow_engine.orientations(p, "mrr4")
    assert angs == [0.0, 90.0, 180.0, 270.0]
    # Truyền L=6000, W=1500 -> phát hiện không góc nào lọt -> tự mở None (free)
    assert sparrow_engine.orientations(p, "mrr4", L=6000.0, W=1500.0) is None


def test_oversized_circle_detected_immediately():
    inp_750 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 750}]}
    inp_749 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 749}]}
    assert sparrow_engine._has_oversized_circle(inp_750) is True
    assert sparrow_engine._has_oversized_circle(inp_749) is False
    log = {}
    assert sparrow_engine.ladder(inp_750, budget=30, log=log) is None
    assert log.get("skipped") == "oversized_circle_for_64gon"


def test_build_output_shifts_f32_boundary_jitter():
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 2, "vertices": sq}]}
    # item_shape đưa vuông 100x100 về tâm (0,0) => tâm tại (50 - 3e-5, 50 - 2e-5) cho min_x = -3e-5, min_y = -2e-5
    placed = [("S", 0.0, (50.0 - 3e-5, 50.0 - 2e-5)), ("S", 0.0, (152.0 - 3e-5, 50.0 - 2e-5))]
    out = sparrow_engine.build_output(inp, placed)
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] == 1, rep["errors"]
    # Lệch lớn thật sự (-50 mm) KHÔNG được dịch lén và phải bị validator từ chối
    bad_out = sparrow_engine.build_output(inp, [("S", 0.0, (0.0, 0.0)), ("S", 0.0, (102.0, 0.0))])
    assert not check(inp, bad_out)["valid"]


def test_ladder_overshoot_bisection_mock(monkeypatch):
    """Giả lập trường hợp nhảy overshoot (10 -> 28) với n_opt thật = 18: ladder phải thu hẹp khung và đạt đúng 18."""
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 20, "vertices": sq}]}  # A=2e5, UB=45
    N_OPT = 18
    tried = []

    def fake_try(ctx, inp_, spec, n, step_dl, t0, workers, sep, seed, orient, opts, trace, wmin):
        tried.append(n)
        if n <= N_OPT:
            # Nếu n=9 (n_start=22 fail -> lùi), giả lập w rất ngắn ở n=10 để ép nhảy vượt quá 18!
            w = 2100.0 if n <= 11 else 6000.0 * n / (N_OPT + 0.2)
            return "ok", {"placements": [{"fake": n}]}, w, None
        wmin[n] = (round(6000.0 * n / N_OPT, 1), 1.0)
        return "fail", None, None, None

    monkeypatch.setattr(sparrow_engine, "_try_n", fake_try)
    log = {}
    out = sparrow_engine.ladder(inp, budget=60.0, start_frac=0.5, log=log)
    assert out == {"placements": [{"fake": N_OPT}]}, (out, tried)
    assert tried[0] == 22  # n_start=22 > 18 -> phải tự lùi ở Pha A rồi leo đúng tới 18!
    assert len(tried) <= 10, tried


def test_ladder_impossible_ub_zero():
    big = [[0.0, 0.0], [4000.0, 0.0], [4000.0, 3000.0], [0.0, 3000.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "B", "quantity": 1, "vertices": big}]}
    log = {}
    t0 = time.monotonic()
    assert sparrow_engine.ladder(inp, budget=30.0, log=log) is None
    assert time.monotonic() - t0 < 2.0
    assert log.get("skipped") == "ub=0"


def test_ladder_tiny_pieces_falls_back_immediately():
    """Đảm bảo input mảnh tí hon (UB*per_set >> MAX_ITEMS) trả None ngay để C1 chạy thay vì kẹt ở trần 3000 mảnh."""
    inp = {"L": 6000, "W": 1500, "pieces": [
        {"id": "s", "quantity": 30, "vertices": [[0, 0], [6, 0], [6, 4], [0, 4]]},
        {"id": "t", "quantity": 10, "vertices": [[0, 0], [8, 0], [0, 5]]},
    ]}
    log = {}
    t0 = time.monotonic()
    assert sparrow_engine.ladder(inp, budget=30.0, log=log) is None
    assert time.monotonic() - t0 < 1.0
    assert "skipped" in log


@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_256_vertices_and_thin_sliver(tmp_path):
    """Mảnh 256 đỉnh cong + mảnh kim rất mảnh (500 x 1.5 mm) với conc=(0.01,0.01) và sep=1.005."""
    # Đa giác 256 đỉnh dạng hình sao lượn sóng nhẹ (CCW, đơn)
    n_v = 256
    wave = [
        [200.0 + (180.0 + 25.0 * math.sin(6 * 2 * math.pi * i / n_v)) * math.cos(2 * math.pi * i / n_v),
         200.0 + (140.0 + 20.0 * math.sin(6 * 2 * math.pi * i / n_v)) * math.sin(2 * math.pi * i / n_v)]
        for i in range(n_v)
    ]
    sliver = [[0.0, 0.0], [500.0, 0.0], [500.0, 1.5], [0.0, 1.5]]
    inp = {"L": 6000, "W": 1500, "pieces": [
        {"id": "W256", "quantity": 2, "vertices": wave},
        {"id": "SLIV", "quantity": 2, "vertices": sliver},
    ]}
    ov = {"engine": "sparrow", "sp_orient": "mrr4", "sp_sep": 1.005, "sp_conc": [0.01, 0.01]}
    out, wall, err = _run_cli(tmp_path, inp, 20, ov)
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 20, (rep["n_strict"], err[-1000:])
    assert wall < 20 + 2.0, wall


# ---------- Integration tests thật với spyrrow ----------

@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_low_density_recovery(tmp_path):
    """Mảnh chữ thập mỏng: diện tích nhỏ (UB ~ 33) nhưng mật độ xếp tối đa < 35% (< start_frac=0.5)!
    Bản cũ đốt hết thời gian ở n=16 rồi trả n=0; bản mới phải tự lùi và xếp được >= 4 bộ hợp lệ."""
    cross = [
        [350, 0], [450, 0], [450, 350], [800, 350], [800, 450], [450, 450],
        [450, 800], [350, 800], [350, 450], [0, 450], [0, 350], [350, 350],
    ]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "X", "quantity": 2, "vertices": cross}]}
    out, wall, err = _run_cli(tmp_path, inp, 25, {"engine": "sparrow", "sp_orient": "mrr4", "sp_sep": 1.005})
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 4, (rep["n_strict"], err[-1000:])
    assert wall < 25 + 2.0, wall


@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_oblique_only_piece(tmp_path):
    """Mảnh chỉ lọt ở 45° (MRR 0°/90° cao 1530 > W=1500): sparrow tự mở góc free cho mảnh này và xếp hợp lệ."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "O", "quantity": 1, "vertices": _beveled_oblique_only()}]}
    out, wall, err = _run_cli(tmp_path, inp, 20, {"engine": "sparrow", "sp_orient": "mrr4", "sp_sep": 1.005})
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 2, (rep["n_strict"], err[-1000:])
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_circle_r750_fast_fallback_to_c1(tmp_path):
    """Hình tròn r=750 (vừa khít W=1500): sparrow phát hiện ngay và nhường C1 đặt >= 3 bộ hợp lệ."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C750", "quantity": 1, "radius": 750}]}
    out, wall, err = _run_cli(tmp_path, inp, 20, {"engine": "sparrow", "geo_hybrid": False})
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 3, (rep["n_strict"], err[-1000:])
    assert "oversized_circle_for_64gon" in err
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_mixed_circles_collinear_offset(tmp_path):
    """Hỗn hợp hình tròn + đa giác lõm có đỉnh thẳng hàng + tọa độ gốc lệch lớn (+1e6, -2e6)."""
    ox, oy = 1_000_000.0, -2_000_000.0
    l_col = [[ox + x, oy + y] for x, y in [
        (0, 0), (150, 0), (300, 0), (300, 80), (80, 80), (80, 160), (80, 240), (0, 240), (0, 120),
    ]]
    inp = {"L": 6000, "W": 1500, "pieces": [
        {"id": "L", "quantity": 2, "vertices": l_col},
        {"id": "C", "quantity": 2, "radius": 90},
    ]}
    out, wall, err = _run_cli(tmp_path, inp, 20, {"engine": "sparrow", "sp_orient": "mrr4", "sp_sep": 1.005})
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 20, (rep["n_strict"], err[-1000:])
    assert wall < 20 + 2.0, wall


@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_warmstart_curriculum(tmp_path):
    """Lộ trình 2 pha (mrr4 -> warm-start free exact) qua CLI: hợp lệ strict và đúng giờ."""
    inp = load_json_strict((DATA / "set_000186.json").read_text(encoding="utf-8"))
    ov = {
        "engine": "sparrow",
        "sp_orient": "mrr4",
        "sp_sep": 1.006,
        "sp_conc": [0.01, 0.01],
        "sp_ws_free": True,
        "sp_ws_exact": True,
        "sp_ws_frac": 0.6,
        "sp_ws_sep2": 1.004,
    }
    out, wall, err = _run_cli(tmp_path, inp, 25, ov)
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 11, (rep["n_strict"], err[-1000:])
    assert wall < 25 + 2.0, wall


def test_build_output_anchor_origin_wall_reclaim():
    """anchor_origin=True tịnh tiến cứng bố cục lệch (+1.005, +1.005) từ jagua-rs về sát (0, 0), giữ hợp lệ strict."""
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 2, "vertices": sq}]}
    # Đặt 2 mảnh tại x_min=1.005, y_min=1.005 và mảnh 2 chạm x_max=6001.004 (span_x=5999.999 <= 6000, span_y=1499.999 <= 1500)
    placed = [("S", 0.0, (51.005, 51.005)), ("S", 0.0, (5951.004, 1451.004))]
    out = sparrow_engine.build_output(inp, placed, anchor_origin=True)
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] == 1, rep["errors"]


@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_sparrow_e19_wall_reclaim_and_tuned(tmp_path):
    """Kiểm nhanh cấu hình E19b (wall_reclaim + sep=1.005 + conc + expl_frac=0.65 + fast_sep) trên ca thật."""
    inp = load_json_strict((DATA / "set_000233.json").read_text(encoding="utf-8"))
    ov = {
        "engine": "sparrow",
        "sp_orient": "mrr4",
        "sp_sep": 1.005,
        "sp_wall_reclaim": True,
        "sp_conc": [0.01, 0.01],
        "sp_expl_frac": 0.65,
        "sp_iter_lim": 120,
        "sp_strike_lim": 2,
    }
    out, wall, err = _run_cli(tmp_path, inp, 20, ov)
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 15, (rep["n_strict"], err[-1000:])
    assert wall < 20 + 2.0, wall
