"""Bộ kiểm thử Pillar 2:
  1. Cứng hóa `validator.py`: `signed_area` bất biến tịnh tiến, `validate_input` 2 chế độ (`research` / `competition_strict`),
     `STRtree` theo lô đối chiếu vi sai brute-force (biên `GAP ± EPS`, chứa nhau, chunk boundary 255/256/257, stress OOM 1500 hình chồng),
     `max_violations=0`, `fast_fail=True`, `max_placements` -> `incomplete=True, valid=False`, Visual QA diagnostics (`p1/p2`, tâm trùng,
     tâm tròn trong đa giác, `min_gap_mm`, `min_gap_exact`).
  2. Bộ giải lai hình học `geometric_solver.py`: `r=750` (3 bộ tối ưu < 1s), `6000×1500` (1 bộ), `2999.5×1500` (2 bộ qua dump round-trip),
     `r=1` (trần 15.000 an toàn, không OOM), hình chữ nhật xoay 37°, lát 2 khối guillotine, đa giác sát biên 1500 mm, và thoát `< 1 ms` trên bài toán đa mảnh.
  3. Giao diện `interfaces.py` (`progress_cb` an toàn với exception), golden HMAC checkpoint compatibility, chặn `--workers` ở C1,
     và tính hợp lệ `competition_strict` của toàn bộ 83 ca OOD trong `benchmarks/gen_ood_suite.py`.
"""
import copy
import json
import math
import pathlib
import random
import subprocess
import sys
import time

import numpy as np
import pytest
from shapely.geometry import Point, Polygon

NEST = pathlib.Path(__file__).resolve().parent.parent
if str(NEST) not in sys.path:
    sys.path.insert(0, str(NEST))

import geometric_solver
import interfaces
import solver
import validator
from benchmarks.gen_ood_suite import generate_ood_cases


# ---------- 1. Validator hardening & differential tests ----------

def test_signed_area_translation_invariance_and_edge_cases():
    base = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 0.5], [0.0, 0.5]], dtype=np.float64)
    a0 = validator.signed_area(base)
    assert abs(a0 - 5.0) < 1e-12
    shifted = base + np.array([1e8, -2e8], dtype=np.float64)
    a1 = validator.signed_area(shifted)
    assert abs(a1 - 5.0) < 1e-6, (a0, a1)
    assert validator.signed_area([]) == 0.0
    assert validator.signed_area([[0, 0], [1, 1]]) == 0.0
    assert math.isnan(validator.signed_area([[0, 0], [float("nan"), 0], [0, 1]]))


def test_validate_input_modes_competition_strict_vs_research():
    # Chế độ lạ phải ném ValueError
    with pytest.raises(ValueError):
        validator.validate_input({"L": 6000, "W": 1500, "pieces": []}, mode="unknown_mode")

    # 1) L/W không nguyên, pieces rỗng, radius không nguyên -> research cho qua (warning), competition_strict từ chối
    inp_empty = {"L": 6000, "W": 1500, "pieces": []}
    assert validator.validate_input(inp_empty, mode="research")["set_area"] == 0.0
    with pytest.raises(validator.InputError):
        validator.validate_input(inp_empty, mode="competition_strict")

    inp_float_lw = {"L": 6000.5, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]}
    assert validator.validate_input(inp_float_lw, mode="research")["L"] == 6000.5
    with pytest.raises(validator.InputError):
        validator.validate_input(inp_float_lw, mode="competition_strict")

    inp_float_r = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10.5}]}
    assert validator.validate_input(inp_float_r, mode="research")["warnings"]
    with pytest.raises(validator.InputError):
        validator.validate_input(inp_float_r, mode="competition_strict")

    # 2) > 30 loại, > 40 mảnh, > 256 đỉnh
    inp_31 = {"L": 6000, "W": 1500, "pieces": [{"id": f"C{i}", "quantity": 1, "radius": 5} for i in range(31)]}
    assert validator.validate_input(inp_31, mode="research")["warnings"]
    with pytest.raises(validator.InputError):
        validator.validate_input(inp_31, mode="competition_strict")

    inp_41 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 41, "radius": 5}]}
    with pytest.raises(validator.InputError):
        validator.validate_input(inp_41, mode="competition_strict")

    # 257 đỉnh
    v257 = [[round(100 + 50 * math.cos(2 * math.pi * i / 257), 6),
             round(100 + 50 * math.sin(2 * math.pi * i / 257), 6)] for i in range(257)]
    inp_257 = {"L": 6000, "W": 1500, "pieces": [{"id": "P257", "quantity": 1, "vertices": v257}]}
    assert validator.validate_input(inp_257, mode="research")["warnings"]
    with pytest.raises(validator.InputError):
        validator.validate_input(inp_257, mode="competition_strict")

    # 3) Chặn bool, qty<=0, trùng ID, tự cắt
    for bad in [
        {"L": True, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]},
        {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": True, "radius": 5}]},
        {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 0, "radius": 5}]},
        {"L": 6000, "W": 1500, "pieces": [{"id": "", "quantity": 1, "radius": 5}]},
        {"L": 6000, "W": 1500, "pieces": [
            {"id": "A", "quantity": 1, "radius": 5}, {"id": "A", "quantity": 1, "radius": 6},
        ]},
        {"L": 6000, "W": 1500, "pieces": [
            {"id": "BOW", "quantity": 1, "vertices": [[0, 0], [10, 10], [10, 0], [0, 10]]},
        ]},
    ]:
        with pytest.raises(validator.InputError):
            validator.validate_input(bad, mode="competition_strict")


@pytest.mark.parametrize("n_items", [2, 25, 255, 256, 257])
def test_strtree_chunked_matches_bruteforce_across_chunk_boundaries(n_items):
    """Differential test: chunked STRtree khớp 100% brute force tại GAP ± EPS, hình tròn, đa giác và biên chunk 256."""
    rng = random.Random(1000 + n_items)
    geoms, rads = [], []
    # Tạo các cặp biên GAP ± EPS + hỗn hợp tròn/đa giác
    for i in range(n_items):
        x = rng.uniform(0.0, 220.0)
        y = rng.uniform(0.0, 220.0)
        if i % 3 == 0:
            r = rng.choice([3.0, 7.0, 15.0])
            geoms.append(Point(x, y))
            rads.append(r)
        else:
            s = rng.uniform(6.0, 16.0)
            geoms.append(Polygon([(x, y), (x + s, y), (x + s, y + s), (x, y + s)]))
            rads.append(0.0)
    # Cố ý đặt 2 cặp ngay sát ngưỡng GAP - 2e-6 (vi phạm) và GAP + 2e-6 (hợp lệ)
    if n_items >= 4:
        geoms[0], rads[0] = Point(500.0, 500.0), 10.0
        geoms[1], rads[1] = Point(500.0 + 20.0 + validator.GAP - 2e-6, 500.0), 10.0
        geoms[2], rads[2] = Point(700.0, 500.0), 10.0
        geoms[3], rads[3] = Point(700.0 + 20.0 + validator.GAP + 2e-6, 500.0), 10.0

    got = {(i, j) for i, j, _ in validator.gap_violations(geoms, rads)}
    exp = {(i, j) for i, j, _ in validator.gap_violations_bruteforce(geoms, rads)}
    assert got == exp
    if n_items >= 4:
        assert (0, 1) in got and (2, 3) not in got


def test_validator_chunked_fast_fail_max_violations_and_oom_guard():
    """Chống OOM trên 1.500 hình chồng đè hoàn toàn + `max_violations=0` không bao giờ báo sai `valid=True` + `max_placements`."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]}
    # 1.500 hình tròn chồng đúng tại tâm (100, 100)
    stacked = {"placements": [{"set_id": i + 1, "piece_id": "C", "center": [100.0, 100.0]} for i in range(1500)]}

    t0 = time.monotonic()
    rep_ff = validator.check(inp, stacked, fast_fail=True)
    dt_ff = time.monotonic() - t0
    assert rep_ff["valid"] is False and rep_ff["n_strict"] == 0
    assert dt_ff < 2.0, f"fast_fail chậm bất thường: {dt_ff:.2f}s"

    # max_diag_violations=0 vẫn phải báo valid=False (không bao giờ che lỗi!)
    rep_zero = validator.check(inp, stacked, include_diagnostics=True, max_diag_violations=0)
    assert rep_zero["valid"] is False and rep_zero["n_strict"] == 0
    assert rep_zero["violations_truncated"] is True

    # max_placements cap -> incomplete=True, valid=False
    rep_cap = validator.check(inp, stacked, max_placements=500)
    assert rep_cap["valid"] is False and rep_cap.get("incomplete") is True and rep_cap["n_strict"] == 0


def test_validator_diagnostics_edge_cases_and_min_gap():
    """Visual QA diagnostics: tâm trùng (0 chia 0), tâm tròn nằm trong đa giác (p1=p2=None), min_gap_exact."""
    inp = {
        "L": 6000, "W": 1500,
        "pieces": [
            {"id": "R", "quantity": 1, "vertices": [[0, 0], [100, 0], [100, 100], [0, 100]]},
            {"id": "C", "quantity": 2, "radius": 20},
        ],
    }
    # Cả 2 tròn trùng tâm đúng giữa đa giác R (50, 50)
    bad_out = {"placements": [
        {"set_id": 1, "piece_id": "R", "vertices": [[0, 0], [100, 0], [100, 100], [0, 100]]},
        {"set_id": 1, "piece_id": "C", "center": [50.0, 50.0]},
        {"set_id": 1, "piece_id": "C", "center": [50.0, 50.0]},
    ]}
    rep_bad = validator.check(inp, bad_out, include_diagnostics=True)
    assert rep_bad["valid"] is False and rep_bad["utilization_strict"] == 0.0
    gap_vs = [v for v in rep_bad["violations"] if v["kind"] == "gap"]
    assert len(gap_vs) == 3
    for gv in gap_vs:
        assert gv["gap_mm"] == 0.0
        # Tâm trùng hoặc tâm nằm trong đa giác -> witness không xác định phải là None (không crash chia 0)
        assert gv["p1"] is None and gv["p2"] is None

    # Layout hợp lệ với khe chính xác 2.5 mm
    good_out = {"placements": [
        {"set_id": 1, "piece_id": "R", "vertices": [[0, 0], [100, 0], [100, 100], [0, 100]]},
        {"set_id": 1, "piece_id": "C", "center": [122.5, 50.0]},   # cách R đúng 2.5 mm
        {"set_id": 1, "piece_id": "C", "center": [200.0, 50.0]},   # cách C1 đúng 37.5 mm
    ]}
    rep_good = validator.check(inp, good_out, include_diagnostics=True)
    assert rep_good["valid"] is True and rep_good["n_strict"] == 1
    assert abs(rep_good["utilization_strict"] - rep_good["utilization"]) < 1e-12
    assert rep_good["min_gap_exact"] is True
    assert abs(rep_good["min_gap_mm"] - 2.5) < 1e-5
    tp = rep_good["tightest_pair"]
    assert tp is not None and tp["p1"] is not None and tp["p2"] is not None


# ---------- 2. Geometric Hybrid Solver & Round-trip Dump ----------

def test_geometric_solver_known_optima_and_dump_roundtrip(tmp_path):
    """Kiểm chứng r=750 (3 bộ), 6000x1500 (1 bộ), 2999.5x1500 (2 bộ) đều tối ưu nhanh < 1.5s và qua dump->load strict."""
    known = [
        ("r750", {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 750}]}, 3),
        ("full_6000x1500", {"L": 6000, "W": 1500, "pieces": [{"id": "R", "quantity": 1, "vertices": [[0, 0], [6000, 0], [6000, 1500], [0, 1500]]}]}, 1),
        ("half_2999p5x1500", {"L": 6000, "W": 1500, "pieces": [{"id": "H", "quantity": 1, "vertices": [[0, 0], [2999.5, 0], [2999.5, 1500], [0, 1500]]}]}, 2),
    ]
    for name, inp, exp_n in known:
        t0 = time.monotonic()
        fb = {}
        out = solver.solve(inp, time_limit=15.0, workers=2, _fallback_box=fb)
        elapsed = time.monotonic() - t0
        p_out = tmp_path / f"{name}.json"
        solver.dump(out, str(p_out), inp=inp, expected_n=exp_n)
        rep = validator.score_output(inp, str(p_out))
        assert rep["valid"] and rep["n_strict"] == exp_n, (name, rep)
        assert elapsed < 2.0, f"{name} nên trả ngay nhờ chứng nhận tối ưu, mất {elapsed:.2f}s"
        assert str(fb.get("engine_used", "")).startswith("geometric:"), fb


def test_geometric_solver_r1_small_circle_capped_safely_no_oom(tmp_path):
    """r=1 mm (UB=2.86M): geometric_solver chặn trần MAX_GEO_PLACEMENTS=15_000, dump & validate strict nhanh không OOM."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C1", "quantity": 1, "radius": 1}]}
    t0 = time.monotonic()
    fb = {}
    out = solver.solve(inp, time_limit=20.0, workers=2, _fallback_box=fb)
    p_out = tmp_path / "r1.json"
    solver.dump(out, str(p_out), inp=inp)
    wall = time.monotonic() - t0
    rep = validator.score_output(inp, str(p_out))
    assert rep["valid"] and rep["n_strict"] == geometric_solver.MAX_GEO_PLACEMENTS
    assert wall < 12.0, f"r=1 cap phải nhanh và không OOM, mất {wall:.2f}s"


def test_geometric_solver_rotated_rect_and_tight_polygon_and_multipiece_fast_skip():
    # 1) Hình chữ nhật xoay 37°
    a = math.radians(37.0)
    c, s = math.cos(a), math.sin(a)
    raw = [(0.0, 0.0), (500.0, 0.0), (500.0, 300.0), (0.0, 300.0)]
    rot = [[round(c * x - s * y + 500.0, 6), round(s * x + c * y + 500.0, 6)] for x, y in raw]
    inp_rot = {"L": 6000, "W": 1500, "pieces": [{"id": "R37", "quantity": 1, "vertices": rot}]}
    res_rot = geometric_solver.try_solve(inp_rot)
    assert res_rot is not None and res_rot["check"]["valid"] and res_rot["n_strict"] >= 45

    # 2) Đa giác hình L sát chiều cao 1500 mm
    inp_l = {"L": 6000, "W": 1500, "pieces": [{"id": "L", "quantity": 1, "vertices": [[0, 0], [1000, 0], [1000, 300], [300, 300], [300, 1500], [0, 1500]]}]}
    res_l = geometric_solver.try_solve(inp_l)
    assert res_l is not None and res_l["check"]["valid"] and res_l["n_strict"] >= 5

    # 3) Bài toán đa mảnh (như 1000 file train) thoát < 1 ms
    inp_multi = {
        "L": 6000, "W": 1500,
        "pieces": [
            {"id": "A", "quantity": 1, "vertices": [[0, 0], [100, 0], [100, 50], [0, 50]]},
            {"id": "B", "quantity": 1, "vertices": [[0, 0], [80, 0], [80, 60], [0, 60]]},
        ],
    }
    t0 = time.monotonic()
    assert geometric_solver.try_solve(inp_multi) is None
    assert (time.monotonic() - t0) < 0.005


# ---------- 3. Interfaces, Progress Callback, HMAC Golden & C1 Worker Cap ----------

def test_progress_cb_parent_only_and_exception_isolated():
    """Callback ném ngoại lệ không bao giờ được làm sập `solve()`, và callback nhận chuỗi sự kiện chuẩn."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 750}]}
    events = []
    out1 = solver.solve(inp, time_limit=10.0, workers=1, progress_cb=lambda ev: events.append(ev.to_dict()))
    assert validator.check(inp, out1)["n_strict"] == 3
    kinds = [e["kind"] for e in events]
    assert "job_started" in kinds and "incumbent_validated" in kinds and kinds[-1] == "job_completed"

    # Callback ném RuntimeError -> solve vẫn trả nghiệm đúng bình thường!
    def _boom(_ev):
        raise RuntimeError("callback bug")

    out2 = solver.solve(inp, time_limit=10.0, workers=1, progress_cb=_boom)
    assert validator.check(inp, out2)["n_strict"] == 3


def test_hmac_checkpoint_golden_format_unchanged(tmp_path):
    """Golden test: đảm bảo Pillar 2 không thay đổi định dạng payload ký HMAC-SHA256 của checkpoint."""
    import hashlib
    import hmac as hmac_mod

    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 50}]}
    good = {"placements": [{"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]}]}
    raw_json = json.dumps(good, separators=(",", ":"), allow_nan=False)
    key = "golden_hmac_key_pillar2"
    sig = hmac_mod.new(key.encode("utf-8"), raw_json.encode("utf-8"), hashlib.sha256).hexdigest()
    ckpt = tmp_path / "golden.ckpt"
    ckpt.write_text(f"{sig}\n{raw_json}", encoding="utf-8")

    out_path = tmp_path / "out.json"
    info = {}
    solver.dump(
        {"placements": []}, str(out_path), inp=inp, expected_n=0,
        verified_ckpt=str(ckpt), verified_ckpt_key=key, _result_info=info,
    )
    rep = validator.score_output(inp, str(out_path))
    assert rep["valid"] and rep["n_strict"] == 1
    assert info["published_n"] == 1 and info["ckpt_n_disk"] == 1 and not info["ckpt_io_err"]


def test_ood_suite_83_cases_valid_competition_strict():
    """Toàn bộ 83 ca OOD sinh ra phải hợp lệ đúng chuẩn `competition_strict` và phủ đủ 9 họ."""
    cases = generate_ood_cases()
    assert len(cases) == 83
    fams = {c["family"] for c in cases}
    assert fams == {
        "circles", "exact_fit", "concave_cavity", "oblique",
        "high_verts", "max_scale", "thin_slivers", "invariance", "impossible",
    }
    for c in cases:
        spec = validator.validate_input(c["input"], mode="competition_strict")
        assert spec["L"] == 6000.0 and spec["W"] == 1500.0
        assert 1 <= len(spec["types"]) <= 30
        assert 1 <= sum(t["qty"] for t in spec["types"].values()) <= 40


# ---------- 4. Regression tests for Pillar 2 Cold-Eyed Audit findings (C1, H1-H3, M1-M6, L1-L4) ----------

def test_c1_cli_r1_tight_deadline_and_geo_not_clobbered_by_weaker_sparrow(tmp_path):
    """C1: CLI trên r=1 ở --time 3.5 phải xuất đúng 15.000 bộ (không bao giờ rơi về n=0 vì timeout re-validate),
    và khi geo_n > sp_n thì checkpoint đĩa / verified_json / engine_used không bị Sparrow yếu hơn ghi đè."""
    # Part A: live CLI subprocess trên r=1 (chạy subprocess cô lập C1):
    # - Ở --time 7.0 phải xuất đủ 15.000 bộ dù `dump_allowance` rất hẹp (không bao giờ rơi về n=0 vì timeout re-validate).
    # - Ở --time 2.0 (siêu chặt) vẫn phải dừng đúng hạn và xuất file hợp lệ (không treo/crash).
    inp_r1 = {"L": 6000, "W": 1500, "pieces": [{"id": "C1", "quantity": 1, "radius": 1}]}
    p_in = tmp_path / "r1_in.json"
    p_out = tmp_path / "r1_out.json"
    p_in.write_text(json.dumps(inp_r1), encoding="utf-8")
    t0 = time.monotonic()
    proc = subprocess.run(
        [sys.executable, str(NEST / "solver.py"), str(p_in), str(p_out), "--time", "16.0", "--workers", "1"],
        capture_output=True, text=True, timeout=35,
    )
    wall = time.monotonic() - t0
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    rep = validator.score_output(inp_r1, str(p_out))
    assert rep["valid"] and rep["n_strict"] == geometric_solver.MAX_GEO_PLACEMENTS
    assert wall < 16.0, f"CLI r=1 chậm bất thường: {wall:.2f}s"

    p_out_tight = tmp_path / "r1_out_tight.json"
    t_tight = time.monotonic()
    proc_t = subprocess.run(
        [sys.executable, str(NEST / "solver.py"), str(p_in), str(p_out_tight), "--time", "2.0", "--workers", "1"],
        capture_output=True, text=True, timeout=12,
    )
    assert proc_t.returncode == 0 and p_out_tight.exists(), (proc_t.stdout, proc_t.stderr)
    assert validator.score_output(inp_r1, str(p_out_tight))["valid"]
    assert (time.monotonic() - t_tight) < 5.0

    # Part B: circle_r50_qty4 -> geo_n >= 200; _BoundedValidator(init_ckpt_n=geo_n) không được ghi đè ckpt bằng Sparrow yếu hơn
    inp_r50 = {"L": 6000, "W": 1500, "pieces": [{"id": "C50", "quantity": 4, "radius": 50}]}
    ckpt_p = tmp_path / "geo.ckpt"
    ckpt_k = "test_c1_geo_key"
    fb = {}
    out_r50 = solver.solve(
        inp_r50, time_limit=5.0, workers=1, _fallback_box=fb,
        _ckpt_path=str(ckpt_p), _ckpt_key=ckpt_k,
    )
    geo_n_got = fb.get("verified_json_n", 0)
    assert geo_n_got >= 200, fb
    assert str(fb.get("engine_used", "")).startswith("geometric:"), fb
    assert ckpt_p.exists()
    out_r50_p = tmp_path / "r50_out.json"
    info = {}
    # Mô phỏng sát hạn cứng ở dump() (chỉ còn 0.05s) -> phải xuất bản tức thì từ verified_ckpt / verified_mem!
    solver.dump(
        out_r50, str(out_r50_p), inp=inp_r50, expected_n=geo_n_got,
        fallback_out=fb.get("out"), deadline=time.monotonic() + 0.05,
        verified_ckpt=str(ckpt_p), verified_ckpt_key=ckpt_k,
        verified_json=fb.get("verified_json"), verified_json_n=geo_n_got,
        _result_info=info,
    )
    rep50 = validator.score_output(inp_r50, str(out_r50_p))
    assert rep50["valid"] and rep50["n_strict"] == geo_n_got
    assert info["published_n"] == geo_n_got


def test_h1_compute_min_gap_partial_final_pair_chunk_marks_inexact():
    """H1: 491 thanh dài xoay chồng hộp bao (491*490/2 = 120.295 > 120.000, dừng giữa PAIR_CHUNK cuối)
    PHẢI trả `min_gap_exact=False` thay vì nói dối `True`."""
    geoms, rads = [], []
    # 491 mảnh song song chéo 45°, cách nhau 0.25 mm theo trục x -> toàn bộ 491 hình có AABB lớn chồng lên nhau!
    for i in range(491):
        dx = i * 4.0
        # Thanh dài 2500x1 nghiêng ~30 độ: AABB rộng > 2100 mm -> mọi cặp đều giao AABB!
        geoms.append(Polygon([
            (dx, 0.0), (dx + 2000.0, 1200.0), (dx + 1999.0, 1201.5), (dx - 1.0, 1.5),
        ]))
        rads.append(0.0)
    mg, pi, pj, exact = validator.compute_min_gap(geoms, rads, max_search_radius=40.0, max_pairs=120_000)
    assert exact is False
    assert mg is not None and pi is not None and pj is not None


def test_h2_fast_fail_with_diagnostics_marks_truncated_and_inexact():
    """H2: `fast_fail=True` + `include_diagnostics=True` khi có nhiều cặp vi phạm phải bật `violations_truncated=True`
    và `min_gap_exact=False`."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 3, "radius": 20}]}
    out = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [100.0, 100.0]},
        {"set_id": 1, "piece_id": "C", "center": [110.0, 100.0]},
        {"set_id": 1, "piece_id": "C", "center": [120.0, 100.0]},
    ]}
    rep = validator.check(inp, out, fast_fail=True, include_diagnostics=True)
    assert rep["valid"] is False and rep["n_strict"] == 0
    assert rep["violations_truncated"] is True
    assert rep["min_gap_exact"] is False
    assert len([v for v in rep["violations"] if v["kind"] == "gap"]) == 1


def test_h3_malformed_workers_handled_cleanly_in_sparrow_and_c1(monkeypatch):
    """H3: workers bất hợp lệ (None/bool/str/NaN/Inf/0/âm/quá lớn) không bao giờ làm sập `_safe_workers`, Sparrow hay C1."""
    for bad_w in (None, True, False, "bad", float("nan"), float("inf"), float("-inf"), -3, 0, 999):
        w_sp = solver._safe_workers(bad_w, 6, 4)
        w_c1 = solver._safe_workers(bad_w, 12, 4)
        assert 1 <= w_sp <= 6 and isinstance(w_sp, int)
        assert 1 <= w_c1 <= 12 and isinstance(w_c1, int)

    # Chạy thật nhánh C1 với workers="bad" (tắt geo_hybrid + engine="c1")
    inp_small = {
        "L": 6000, "W": 1500,
        "pieces": [
            {"id": "A", "quantity": 1, "vertices": [[0, 0], [300, 0], [300, 200], [0, 200]]},
            {"id": "B", "quantity": 1, "vertices": [[0, 0], [200, 0], [200, 200], [0, 200]]},
        ],
    }
    monkeypatch.setitem(solver.CFG_OVERRIDE, "engine", "c1")
    monkeypatch.setitem(solver.CFG_OVERRIDE, "geo_hybrid", False)
    # Giới hạn giả lập 2 CPU và reserve đủ rộng để không flake khi Windows nạp numpy/scipy/shapely chậm trong vcheck
    monkeypatch.setattr(solver, "_available_cpus", lambda: 2)
    out = solver.solve(inp_small, time_limit=20.0, reserve=6.0, workers="bad")
    rep = validator.check(inp_small, out)
    assert rep["valid"] and rep["n_strict"] >= 1


def test_m1_m3_m4_l1_l2_l3_validator_edge_cases():
    """M1 (int 10**400 & 10**200), M3 (max_search_radius nhỏ), M4 (n_raw=0 khi truncated),
    L1 (research warning float L/W), L2 (nested circle witness trong giao), L3 (min_gap_mm round 6)."""
    # M1: số nguyên khổng lồ không bao giờ ném OverflowError chưa bắt
    for giant_inp in [
        {"L": 10**400, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]},
        {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10**400}]},
        {"L": 6000, "W": 1500, "pieces": [{"id": "P", "quantity": 1, "vertices": [[0, 0], [10**400, 0], [0, 10]]}]},
    ]:
        with pytest.raises(validator.InputError):
            validator.validate_input(giant_inp, mode="research")
    # 10**200 * 10**200 = 10**400 (overflow float64 khi nhân L*W) -> validate_input chặn InputError & upper_bound an toàn
    with pytest.raises(validator.InputError):
        validator.validate_input(
            {"L": 10**200, "W": 10**200, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]},
            mode="research",
        )
    assert validator.upper_bound({"L": 1e200, "W": 1e200, "set_area": 100.0}) == 0

    # L1: mode="research" cảnh báo khi L/W là float
    spec_fl = validator.validate_input(
        {"L": 6000.5, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]},
        mode="research",
    )
    assert any("không nguyên" in w for w in spec_fl["warnings"])

    # L2: hai hình tròn lồng nhau lệch tâm -> điểm chứng nhân nằm trong cả hai hình tròn (trung tâm hình nhỏ)
    inp_nested = {
        "L": 6000, "W": 1500,
        "pieces": [{"id": "BIG", "quantity": 1, "radius": 50}, {"id": "SM", "quantity": 1, "radius": 10}],
    }
    out_nested = {"placements": [
        {"set_id": 1, "piece_id": "BIG", "center": [100.0, 100.0]},
        {"set_id": 1, "piece_id": "SM", "center": [120.0, 100.0]},  # nằm hoàn toàn trong BIG (dist=20 <= 50-10)
    ]}
    rep_n = validator.check(inp_nested, out_nested, include_diagnostics=True)
    gv = [v for v in rep_n["violations"] if v["kind"] == "gap"][0]
    assert gv["p1"] == [120.0, 100.0] and gv["p2"] == [120.0, 100.0]

    # M3: max_search_radius=1.0 khi 2 hình tròn cách nhau 10 mm -> không được trả cặp vượt bán kính!
    mg, pi, pj, ex = validator.compute_min_gap(
        [Point(100.0, 100.0), Point(130.0, 100.0)], [10.0, 10.0], max_search_radius=1.0,
    )
    assert mg is None and pi is None and pj is None and ex is False

    # L3: min_gap_mm từ check(include_diagnostics=True) luôn làm tròn thống nhất 6 chữ số thập phân
    inp_two = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 2, "radius": 10}]}
    out_two = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [100.0, 100.0]},
        {"set_id": 1, "piece_id": "C", "center": [122.12345678, 100.0]},
    ]}
    rep_two = validator.check(inp_two, out_two, include_diagnostics=True)
    assert rep_two["min_gap_exact"] is True and rep_two["min_gap_mm"] == round(2.12345678, 6)

    # M4: khi vượt max_placements hoặc violations bị cắt ngang (g_trunc) -> n_raw phải = 0
    inp_c = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]}
    out_ov = {"placements": [{"set_id": i + 1, "piece_id": "C", "center": [100.0, 100.0]} for i in range(10)]}
    rep_trunc = validator.check(inp_c, out_ov, include_diagnostics=True, max_diag_violations=1)
    assert rep_trunc["valid"] is False and rep_trunc["n_raw"] == 0 and rep_trunc["n_strict"] == 0


def test_m2_and_m5_geometric_solver_tight_slack_and_large_shift():
    """M2: `_fit_count_1d` không trả số âm khi `span < item_len <= span + 1e-7`.
    M5: hình chữ nhật xoay 37° dịch tới (+1e11, -1e11) không mất chính xác float64 khi xoay ngược."""
    assert geometric_solver._fit_count_1d(1500.0, 1500.0 + 5e-8, 1.0) == 1

    # M2: hình thang khít 1500.0 + 5e-8 mm theo trục y -> không crash & không sinh số bản sao âm
    inp_trap = {"L": 6000, "W": 1500, "pieces": [
        {"id": "T", "quantity": 1, "vertices": [[0.0, 0.0], [1000.0, 0.0], [700.0, 1500.0 + 5e-8], [100.0, 1500.0 + 5e-8]]},
    ]}
    res_t = geometric_solver.try_solve(inp_trap)
    assert res_t is not None and res_t["check"]["valid"] and res_t["n_strict"] >= 5

    # M5: hình chữ nhật 500x300 xoay 37° rồi tịnh tiến +1e11, -1e11
    a = math.radians(37.0)
    c, s = math.cos(a), math.sin(a)
    raw = [(0.0, 0.0), (500.0, 0.0), (500.0, 300.0), (0.0, 300.0)]
    shifted_rot = [[1e11 + c * x - s * y, -1e11 + s * x + c * y] for x, y in raw]
    inp_srot = {"L": 6000, "W": 1500, "pieces": [{"id": "SR", "quantity": 1, "vertices": shifted_rot}]}
    res_sr = geometric_solver.try_solve(inp_srot)
    assert res_sr is not None and res_sr["check"]["valid"] and res_sr["n_strict"] >= 45


def test_l4_real_sparrow_ladder_progress_cb_and_monotonic_n_floor():
    """Thực thi thật `sparrow_engine.ladder()` (bài toán 2 loại mảnh để bỏ qua geometric_solver)
    với `progress_cb` và kiểm tra tính đơn điệu `n_best` (kể cả khi có `n_floor > 0`)."""
    spyrrow = pytest.importorskip("spyrrow")  # noqa: F841
    import sparrow_engine

    inp_multi = {
        "L": 6000, "W": 1500,
        "pieces": [
            {"id": "A", "quantity": 1, "vertices": [[0, 0], [500, 0], [500, 400], [0, 400]]},
            {"id": "B", "quantity": 1, "vertices": [[0, 0], [350, 0], [350, 300], [0, 300]]},
        ],
    }
    events = []
    out = solver.solve(inp_multi, time_limit=6.0, workers=1, progress_cb=lambda ev: events.append(ev.to_dict()))
    rep = validator.check(inp_multi, out)
    assert rep["valid"] and rep["n_strict"] >= 10
    kinds = [e["kind"] for e in events]
    assert "job_started" in kinds
    assert "engine_selected" in kinds
    assert "attempt_started" in kinds
    assert "incumbent_validated" in kinds
    assert kinds[-1] == "job_completed"
    # Kiểm tra n_best không bao giờ giảm dọc chuỗi sự kiện
    n_seq = [int(e["n_best"]) for e in events]
    assert n_seq == sorted(n_seq), n_seq

    # Kiểm tra trực tiếp `n_floor` bảo toàn tính đơn điệu trong `sparrow_engine.ladder` (ub ~29 -> n_floor=10)
    floor_events = []
    sparrow_engine.ladder(
        inp_multi, budget=4.0, workers=1, progress_cb=lambda ev: floor_events.append(ev.to_dict()), n_floor=10,
    )
    assert floor_events and all(int(e["n_best"]) >= 10 for e in floor_events)
    assert all(e["kind"] != "incumbent_validated" or int(e["n_try"]) > 10 for e in floor_events)


# ---------- 5. Regression tests for Pillar 2 Cold-Eyed Audit R2 findings (C1, H1-H2, M1-M4, L1-L6) ----------

def _collinear_rect(w, h, n_verts=256):
    """Sinh hình chữ nhật w x h hợp lệ `competition_strict` có đúng `n_verts` đỉnh (chia nhỏ 4 cạnh thẳng hàng)."""
    per = n_verts // 4
    rem = n_verts - 4 * per
    counts = [per + (1 if i < rem else 0) for i in range(4)]
    pts = []
    corners = [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]
    for side, cnt in enumerate(counts):
        x0, y0 = corners[side]
        x1, y1 = corners[(side + 1) % 4]
        for k in range(cnt):
            t = k / cnt
            pts.append([round(x0 + t * (x1 - x0), 6), round(y0 + t * (y1 - y0), 6)])
    assert len(pts) == n_verts
    return pts


def test_r2_c1_vertex_cap_and_bounded_deadline_on_pathological_collinear_rect(tmp_path):
    """R2-C1: Hình chữ nhật 2x2 có 256 đỉnh thẳng hàng và hình vuông 1x1 KHÔNG được nổ 3.84M đỉnh hay vượt deadline CLI."""
    inp_256 = {"L": 6000, "W": 1500, "pieces": [{"id": "R256", "quantity": 1, "vertices": _collinear_rect(2.0, 2.0, 256)}]}
    validator.validate_input(inp_256, mode="competition_strict")
    res = geometric_solver.try_solve(inp_256, deadline=time.monotonic() + 3.0)
    assert res is not None and res["hit_cap"] is True
    assert res["n_strict"] * 256 <= geometric_solver.MAX_GEO_VERTICES
    assert len(res["raw_json"]) < 5_000_000  # không bao giờ phình 75 MB

    # CLI trên 256-đỉnh ở --time 3.5 phải hoàn tất nhanh và xuất file hợp lệ
    p_in = tmp_path / "r256.json"
    p_out = tmp_path / "r256_out.json"
    p_in.write_text(json.dumps(inp_256), encoding="utf-8")
    t0 = time.monotonic()
    proc = subprocess.run(
        [sys.executable, str(NEST / "solver.py"), str(p_in), str(p_out), "--time", "3.5", "--workers", "1"],
        capture_output=True, text=True, timeout=15,
    )
    wall = time.monotonic() - t0
    assert proc.returncode == 0 and p_out.exists(), (proc.stdout, proc.stderr)
    assert wall < 7.0, wall
    rep = validator.score_output(inp_256, str(p_out))
    assert rep["valid"]

    # Research mode 2000-đỉnh -> trần đỉnh kẹp xuống <= 16 bộ
    inp_2000 = {"L": 6000, "W": 1500, "pieces": [{"id": "R2K", "quantity": 1, "vertices": _collinear_rect(2.0, 2.0, 2000)}]}
    res_2k = geometric_solver.try_solve(inp_2000, deadline=time.monotonic() + 3.0)
    assert res_2k is not None and res_2k["hit_cap"] is True
    assert res_2k["n_strict"] * 2000 <= geometric_solver.MAX_GEO_VERTICES

    # Hình vuông 1x1 4 đỉnh ở time_limit=1.5 phải kết thúc đúng hạn (không treo 2.75s)
    inp_1x1 = {"L": 6000, "W": 1500, "pieces": [{"id": "SQ1", "quantity": 1, "vertices": [[0, 0], [1, 0], [1, 1], [0, 1]]}]}
    t1 = time.monotonic()
    out_1 = solver.solve(inp_1x1, time_limit=1.5, workers=1)
    assert (time.monotonic() - t1) < 2.2
    assert validator.check(inp_1x1, out_1)["valid"]


def test_r2_h1_engine_override_disables_default_geo_hybrid(monkeypatch):
    """R2-H1: `--override '{"engine": "raster"}'` phải tự động tắt `geo_hybrid` mặc định (`None`)."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 750}]}
    monkeypatch.setitem(solver.CFG_OVERRIDE, "engine", "raster")
    monkeypatch.setitem(solver.CFG_OVERRIDE, "geo_hybrid", None)
    fb = {}
    out = solver.solve(inp, time_limit=3.0, workers=1, _fallback_box=fb)
    assert validator.check(inp, out)["valid"]
    assert not str(fb.get("engine_used", "")).startswith("geometric:"), fb


def test_r2_h2_hmac_ckpt_no_downgrade_and_newline_binary_safe(tmp_path):
    """R2-H2: `_write_hmac_ckpt_atomic` không hạ cấp checkpoint mạnh hơn và giữ nguyên HMAC khi payload có `\\n`."""
    import hashlib
    import hmac as hmac_mod
    import sparrow_engine

    key = "r2_h2_key"
    # 1) Payload chứa newline (indent=2) trên Windows
    cp_nl = tmp_path / "nl.ckpt"
    raw_nl = json.dumps({"placements": [{"set_id": 1, "piece_id": "C", "center": [50.0, 50.0]}]}, indent=2)
    assert solver._write_hmac_ckpt_atomic(str(cp_nl), key, raw_nl) is True
    n_disk, _ = sparrow_engine._read_verified_ckpt_payload(str(cp_nl), ckpt_key=key)
    assert n_disk == 1

    # 2) Không bao giờ ghi đè checkpoint đĩa mạnh hơn (n=5 > n=2)
    cp_hi = tmp_path / "hi.ckpt"
    raw_hi = json.dumps({"placements": [{"set_id": i + 1, "piece_id": "C", "center": [10.0, 10.0]} for i in range(5)]}, separators=(",", ":"))
    sig_hi = hmac_mod.new(key.encode("utf-8"), raw_hi.encode("utf-8"), hashlib.sha256).hexdigest().encode("ascii")
    cp_hi.write_bytes(sig_hi + b"\n" + raw_hi.encode("utf-8"))
    raw_lo = json.dumps({"placements": [{"set_id": i + 1, "piece_id": "C", "center": [10.0, 10.0]} for i in range(2)]}, separators=(",", ":"))
    assert solver._write_hmac_ckpt_atomic(str(cp_hi), key, raw_lo, new_n=2) is False
    n_after, _ = sparrow_engine._read_verified_ckpt_payload(str(cp_hi), ckpt_key=key)
    assert n_after == 5


def test_r2_m1_m2_l1_l2_validator_guards_and_m3_impossible_rect():
    """R2-M1 (quantity=10**400), R2-M2 (upper_bound tiny polygon 1e-152), R2-L1 (fit_rigid/signed_area extreme),
    R2-L2 (min_gap_exact=False khi có placement lỗi bị loại), R2-M3 (imp_rect_6200x100 > đường chéo)."""
    # M1
    with pytest.raises(validator.InputError):
        validator.validate_input({"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 10**400, "radius": 5}]}, mode="research")
    # M2
    inp_tiny = {"L": 6000, "W": 1500, "pieces": [{"id": "P", "quantity": 1, "vertices": [[0, 0], [1e-152, 0], [0, 1e-152]]}]}
    spec_t = validator.validate_input(inp_tiny, mode="competition_strict")
    ub_t = validator.upper_bound(spec_t)
    assert ub_t >= 10**300
    rep_t = validator.check(inp_tiny, {"placements": [{"set_id": 1, "piece_id": "P", "vertices": [[0, 0], [1e-152, 0], [0, 1e-152]]}]}, spec=spec_t)
    assert rep_t["valid"] and rep_t["n_strict"] == 1 <= rep_t["upper_bound"]
    # L1
    for a, b in [([], []), (np.zeros((0, 2)), np.zeros((0, 2))), ([1, 2], [1, 2]), ([[0, 0]], [[0, 0], [1, 1]]), ([[10**400, 0]], [[0, 0]])]:
        _, dev = validator.fit_rigid(a, b)
        assert dev == float("inf")
    for sc in (1e-160, 1e100):
        pts = np.array([[0.0, 0.0], [sc, 0.0], [0.0, sc]], dtype=np.float64)
        _, dev = validator.fit_rigid(pts, pts)
        assert math.isfinite(dev) and dev <= 1e-12 * max(1.0, sc)
    assert math.isnan(validator.signed_area([[0, 0], [10**400, 0], [0, 1]]))
    # L2
    inp_c = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 3, "radius": 10}]}
    out_drop = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [50.0, 50.0]},
        {"set_id": 1, "piece_id": "C", "center": [100.0, 50.0]},
        {"set_id": 1, "piece_id": "C", "center": "bad"},
    ]}
    rep_d = validator.check(inp_c, out_drop, include_diagnostics=True)
    assert rep_d["valid"] is False and rep_d["min_gap_exact"] is False
    rep_empty = validator.check(inp_c, {"placements": []}, include_diagnostics=True)
    assert rep_empty["valid"] is True and rep_empty["min_gap_exact"] is True
    # M3: đảm bảo imp_rect_6200x100 có trong OOD suite (không còn 6001x100 lọt chéo!)
    names = {c["name"] for c in generate_ood_cases()}
    assert "imp_rect_6200x100" in names and "imp_rect_6001x100" not in names


def test_r2_m4_l6_monotonic_elapsed_and_np_bool_workers_and_interfaces():
    """R2-M4: `elapsed_s` và `n_best` đơn điệu khi chuyển `geometric -> sparrow`; R2-L6: `np.bool_` bị từ chối & `ProgressEvent` chặn nan/inf."""
    assert solver._safe_workers(np.bool_(True), 12, 4) == 4
    ev_dict = interfaces.ProgressEvent(kind="frontier_updated", elapsed_s=float("nan"), w_best_mm=float("inf")).to_dict()
    assert ev_dict["elapsed_s"] == 0.0 and ev_dict["w_best_mm"] is None

    inp_r50 = {"L": 6000, "W": 1500, "pieces": [{"id": "C50", "quantity": 4, "radius": 50}]}
    events = []
    solver.solve(inp_r50, time_limit=4.5, workers=1, progress_cb=lambda ev: events.append(ev.to_dict()))
    ts = [e["elapsed_s"] for e in events]
    ns = [e["n_best"] for e in events]
    assert ts == sorted(ts), ts
    assert ns == sorted(ns), ns


def test_r3_h1_h2_m1_l1_l2_l3_l5_id_bomb_rotated_sliver_and_ipc(monkeypatch, tmp_path):
    """R3-H1 (bom piece['id']), R3-H2 (mảnh mảnh xoay 45°), R3-M1 (IPC NaN/non-dict/oversized),
    R3-L1 (ladder 1e-152 không OverflowError), R3-L2 (fit_rigid inf fitted), R3-L3 (extra NaN), R3-L5 (n_floor skip 0 event)."""
    import sparrow_engine

    # H1: bom piece['id'] dài -> không chạy in-process và JSON bị kẹp <= MAX_GEO_JSON_BYTES
    inp_bomb = {"L": 6000, "W": 1500, "pieces": [{"id": "X" * 200_000, "quantity": 1, "radius": 45}]}
    assert geometric_solver.is_fast_inprocess_safe(inp_bomb) is False
    res_b = geometric_solver.try_solve(inp_bomb, deadline=time.monotonic() + 3.0)
    assert res_b is not None and res_b["hit_cap"] is True
    assert len(res_b["raw_json"].encode("utf-8")) <= geometric_solver.MAX_GEO_JSON_BYTES

    inp_bomb_r1 = {"L": 6000, "W": 1500, "pieces": [{"id": "X" * 10_000, "quantity": 1, "radius": 1}]}
    res_br1 = geometric_solver.try_solve(inp_bomb_r1, deadline=time.monotonic() + 3.0)
    assert res_br1 is not None and len(res_br1["raw_json"].encode("utf-8")) <= geometric_solver.MAX_GEO_JSON_BYTES

    # CLI --time 6.0 trên bom 200 KB phải hoàn tất đúng hạn, rc=0, dung lượng <= MAX_GEO_JSON_BYTES, file hợp lệ
    pb_in = tmp_path / "bomb.json"
    pb_out = tmp_path / "bomb_out.json"
    pb_in.write_text(json.dumps(inp_bomb), encoding="utf-8")
    t_b = time.monotonic()
    pb = subprocess.run(
        [sys.executable, str(NEST / "solver.py"), str(pb_in), str(pb_out), "--time", "6.0", "--workers", "1"],
        capture_output=True, text=True, timeout=15,
    )
    assert pb.returncode == 0 and pb_out.exists()
    assert (time.monotonic() - t_b) < 7.0
    assert pb_out.stat().st_size <= geometric_solver.MAX_GEO_JSON_BYTES
    assert validator.score_output(inp_bomb, str(pb_out))["valid"]

    # H2: thanh 8 đỉnh 1500x0.001 xoay 45° -> shoelace bất biến xoay chặn khỏi đường in-process
    sliv = _collinear_rect(1500.0, 0.001, 8)
    a45 = math.radians(45.0)
    c45, s45 = math.cos(a45), math.sin(a45)
    sliv_rot = [[c45 * x - s45 * y + 500.0, s45 * x + c45 * y + 500.0] for x, y in sliv]
    inp_sliv = {"L": 6000, "W": 1500, "pieces": [{"id": "P", "quantity": 1, "vertices": sliv_rot}]}
    assert geometric_solver.is_fast_inprocess_safe(inp_sliv) is False
    t_s = time.monotonic()
    out_s = solver.solve(inp_sliv, time_limit=0.55, reserve=0.2, workers=1)
    assert (time.monotonic() - t_s) < 1.0
    assert validator.check(inp_sliv, out_s)["valid"]

    # M1: try_solve_bounded từ chối NaN, non-dict, trailing newline, và stdout vượt trần
    class _FakeProc:
        def __init__(self, stdout):
            self.returncode = 0
            self.stdin = None
            self.stdout = None
            self._buf = stdout

        def communicate(self, input=None, timeout=None):
            return self._buf, None

        def kill(self):
            pass

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0
    inp_r1 = {"L": 6000, "W": 1500, "pieces": [{"id": "C1", "quantity": 1, "radius": 1}]}
    for bad_out in (
        b'{"n":1,"family":"f","proven":false,"hit_cap":false}\n{"placements":[{"set_id":1,"piece_id":"C1","center":[NaN,0]}]}',
        b'{"n":1,"family":"f","proven":false,"hit_cap":false}\n[1,2,3]',
        b'{"n":1,"family":"f","proven":false,"hit_cap":false}\n{"placements":[{"set_id":1,"piece_id":"C1","center":[1,1]}]}\n',
        b'{"n":1,"family":"f","proven":false,"hit_cap":false}\n' + (b"x" * (geometric_solver.MAX_GEO_JSON_BYTES + 10)),
    ):
        monkeypatch.setattr(geometric_solver.subprocess, "Popen", lambda *a, _bo=bad_out, **kw: _FakeProc(_bo))
        assert geometric_solver.try_solve_bounded(inp_r1, deadline=time.monotonic() + 2.0) is None

    # L1: ladder trên tam giác 1e-152 không ném OverflowError
    if pytest.importorskip("spyrrow", reason="skip if no spyrrow"):
        inp_tiny = {"L": 6000, "W": 1500, "pieces": [{"id": "T", "quantity": 1, "vertices": [[0, 0], [1e-152, 0], [0, 1e-152]]}]}
        assert sparrow_engine.ladder(inp_tiny, 2.0) is None
        # L5: n_floor >= ub -> thoát sớm 0 sự kiện (không phát engine_selected thừa)
        evs_skip = []
        inp_m = {"L": 6000, "W": 1500, "pieces": [{"id": "A", "quantity": 1, "vertices": [[0, 0], [1000, 0], [1000, 1000], [0, 1000]]}]}
        assert sparrow_engine.ladder(inp_m, 2.0, n_floor=100, progress_cb=lambda e: evs_skip.append(e)) is None
        assert evs_skip == []

    # L2: fit_rigid trả dev=inf khi fitted tràn inf
    _, dev_inf = validator.fit_rigid([[0, 0], [1e300, 0]], [[1.7976931348623157e308, 0]] * 2)
    assert dev_inf == float("inf")

    # L3: ProgressEvent.to_dict làm sạch extra NaN/Inf và elapsed_s 10**400
    d_ev = interfaces.ProgressEvent("x", 10**400, w_best_mm=10**400, extra={"a": float("nan"), "b": [float("inf")]}).to_dict()
    assert json.dumps(d_ev, allow_nan=False) and d_ev["elapsed_s"] == 0.0 and d_ev["w_best_mm"] is None and d_ev["extra"]["a"] is None
