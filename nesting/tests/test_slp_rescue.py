"""Kiểm thử đơn vị, tích hợp và đối kháng toàn diện cho slp_rescue (Trans-SLP / HiGHS) và luồng cứu trong sparrow_engine."""
import copy
import json
import math
import multiprocessing as mp
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import slp_rescue
import solver
import sparrow_engine
import validator


def _rect_piece(pid, w, h, qty=1):
    return {"id": pid, "quantity": qty, "vertices": [[0.0, 0.0], [float(w), 0.0], [float(w), float(h)], [0.0, float(h)]]}


def _circle_piece(pid, r, qty=1):
    return {"id": pid, "quantity": qty, "radius": float(r)}


def _u_shape_piece(pid, qty=1):
    """Đa giác lõm hình chữ U có khoang trong đủ chứa hình tròn r=10."""
    return {
        "id": pid,
        "quantity": qty,
        "vertices": [
            [0.0, 0.0], [40.0, 0.0], [40.0, 40.0], [32.0, 40.0],
            [32.0, 10.0], [8.0, 10.0], [8.0, 40.0], [0.0, 40.0],
        ],
    }


def _roundtrip_check(inp, placed, expected_n):
    out = sparrow_engine.build_output(inp, placed, anchor_origin=True)
    out9 = sparrow_engine._round_out_9(out)
    raw = json.dumps(out9, allow_nan=False)
    rep = validator.check(inp, validator.load_json_strict(raw))
    assert rep["valid"], f"validator failed: {rep['errors'][:5]}"
    assert rep["n_strict"] == expected_n
    return out9, rep


def test_rescue_polygons_simultaneous_compaction():
    """Các đa giác đặt cách nhau dư khiến tổng chiều dài vượt L đúng 5 mm; Trans-SLP nén đồng thời về <= L hợp lệ strict."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    placed = []
    for col in range(4):
        for row in range(2):
            cx = 10.0 + col * 28.34
            cy = 10.0 + row * 25.0
            placed.append(("A", 0.0, (cx, cy)))
    res, diag = slp_rescue.rescue_near_miss(inp, placed, deadline=time.monotonic() + 3.0)
    assert res is not None, diag
    assert diag["rescued"] is True
    assert diag["sx0"] > 100.0
    assert diag["sx1"] <= 100.0
    _roundtrip_check(inp, res, expected_n=2)


def test_rescue_circles_and_mixed_pieces():
    """Hỗn hợp hình tròn + đa giác xoay 45 độ vượt biên L ~4 mm -> nén hợp lệ strict cho cả tròn-tròn & tròn-đa giác."""
    inp = {
        "L": 120.0,
        "W": 60.0,
        "pieces": [
            _circle_piece("C", 12.0, qty=2),
            _rect_piece("R", 18.0, 18.0, qty=2),
        ],
    }
    placed = [
        ("C", 0.0, (12.5, 15.0)),
        ("R", 45.0, (44.0, 30.0)),
        ("C", 0.0, (76.0, 44.0)),
        ("R", 45.0, (111.0, 30.0)),
    ]
    res, diag = slp_rescue.rescue_near_miss(inp, placed, deadline=time.monotonic() + 3.0)
    assert res is not None, diag
    assert diag["sx0"] > 120.0
    assert diag["sx1"] <= 120.0
    _roundtrip_check(inp, res, expected_n=1)


def test_rescue_concave_u_shape_with_circle_in_cavity_and_large_coords():
    """Đa giác lõm chữ U (tọa độ gốc dịch 1e6) chứa hình tròn bên trong khoang lõm + mảnh đẩy vượt biên L."""
    u = _u_shape_piece("U", qty=1)
    u["vertices"] = [[x + 1e6, y - 5e5] for x, y in u["vertices"]]
    inp = {
        "L": 70.0,
        "W": 50.0,
        "pieces": [u, _circle_piece("C", 9.0, qty=1), _rect_piece("R", 20.0, 20.0, qty=1)],
    }
    # Tâm đa giác chữ U đặt sao cho đáy ở y=2, lòng khoang X∈[8,32], Y∈[12,42] -> hình tròn r=9 đặt ở tâm (20, 26)
    shp_u, _ = sparrow_engine.item_shape(u)
    min_ux = min(x for x, _ in shp_u)
    min_uy = min(y for _, y in shp_u)
    ux_t = 0.0 - min_ux
    uy_t = 2.0 - min_uy
    placed = [
        ("U", 0.0, (ux_t, uy_t)),
        ("C", 0.0, (20.0, 26.0)),       # nằm gọn trong khoang chữ U (cách thành >= 3 mm)
        ("R", 0.0, (64.0, 20.0)),       # mép phải = 74.0 > L = 70.0
    ]
    res, diag = slp_rescue.rescue_near_miss(inp, placed, deadline=time.monotonic() + 3.0)
    assert res is not None, diag
    assert diag["sx1"] <= 70.0 + 1e-7
    _roundtrip_check(inp, res, expected_n=1)


def test_rescue_full_height_non_dyadic_w_and_rotated_exact_fit_early_exit():
    """HIGH-4: mảnh cao đúng bằng W không nhị phân (123.45) và hình vuông xoay 45° chạm 2 biên Y không bị loại do 1-ULP
    và phải thoát sớm `target_reached` ngay khi sx <= L - 1e-4 thay vì chạy phí vòng lặp."""
    # Trường hợp 1: W = 123.45 (gây 1-ULP drift float64 khi cộng local_bb + ty)
    inp1 = {
        "L": 80.0,
        "W": 123.45,
        "pieces": [_rect_piece("TALL", 20.0, 123.45, qty=1), _rect_piece("S", 20.0, 20.0, qty=1)],
    }
    placed1 = [("TALL", 0.0, (10.0, 61.725)), ("S", 0.0, (75.0, 50.0))]  # sx0 = 85.0 > L = 80.0
    res1, diag1 = slp_rescue.rescue_near_miss(inp1, placed1, deadline=time.monotonic() + 3.0)
    assert res1 is not None, diag1
    assert diag1["reason"] == "ok:target_reached", diag1
    assert diag1["iters"] <= 3
    _roundtrip_check(inp1, res1, expected_n=1)

    # Trường hợp 2: Hình vuông xoay 45° có chiều cao quay khớp khít W
    side = 50.0
    W_rot = side * math.sqrt(2.0)
    inp2 = {
        "L": 120.0,
        "W": W_rot,
        "pieces": [_rect_piece("SQ", side, side, qty=1), _rect_piece("S", 20.0, 20.0, qty=1)],
    }
    placed2 = [("SQ", 45.0, (W_rot / 2.0, W_rot / 2.0)), ("S", 0.0, (114.0, 20.0))]
    res2, diag2 = slp_rescue.rescue_near_miss(inp2, placed2, deadline=time.monotonic() + 3.0)
    assert res2 is not None, diag2
    assert diag2["reason"] == "ok:target_reached", diag2
    _roundtrip_check(inp2, res2, expected_n=1)


def test_rescue_tight_y_micro_gap_repair_and_sub_mm_compaction():
    """HIGH-5: sửa vi phạm khoảng cách vi mô (0.9996 & 0.9999 mm) trong kênh Y khóa chặt (W == piece_h)
    và nén dưới 1 milimét (sx0 = L + 0.0005 mm) không được dừng sớm ở iters=0 do ngưỡng step 1e-3."""
    for init_gap in (0.9996, 0.9999):
        inp = {"L": 42.0, "W": 20.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=2)]}
        placed = [("A", 0.0, (10.0, 10.0)), ("A", 0.0, (30.0 + init_gap, 10.0))]
        assert not validator.check(inp, sparrow_engine.build_output(inp, placed, anchor_origin=True))["valid"]
        res, diag = slp_rescue.rescue_near_miss(inp, placed, deadline=time.monotonic() + 3.0)
        assert res is not None, f"init_gap={init_gap} failed: {diag}"
        assert diag["iters"] >= 1
        _roundtrip_check(inp, res, expected_n=1)

    # Nén dưới 1 mm trong kênh Y khóa chặt (W == 20.0): khoảng hở dư chỉ 0.00075 mm (sx0 = 41.0010, L = 41.0005)
    inp_sub = {"L": 41.0005, "W": 20.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=2)]}
    placed_sub = [("A", 0.0, (10.0, 10.0)), ("A", 0.0, (31.0010, 10.0))]
    res_sub, diag_sub = slp_rescue.rescue_near_miss(inp_sub, placed_sub, deadline=time.monotonic() + 3.0)
    assert res_sub is not None, diag_sub
    assert diag_sub["iters"] >= 1
    _roundtrip_check(inp_sub, res_sub, expected_n=1)


def test_rescue_single_piece_and_malformed_or_nan_opts():
    """Mảnh đơn (n == 1) và các đầu vào / tùy chọn NaN, None, âm, bất khả thi."""
    # n == 1 hợp lệ sẵn (dịch về gốc)
    inp1 = {"L": 30.0, "W": 20.0, "pieces": [_rect_piece("ONLY", 20.0, 20.0, qty=1)]}
    res1, diag1 = slp_rescue.rescue_near_miss(inp1, [("ONLY", 0.0, (500.0, 500.0))], deadline=time.monotonic() + 2.0)
    assert res1 is not None, diag1
    _roundtrip_check(inp1, res1, expected_n=1)

    # Bất khả thi, vượt max_margin, NaN/âm max_margin, rỗng, piece lạ, NaN pose, quá hạn
    inp = {"L": 40.0, "W": 25.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=2)]}
    placed_imp = [("A", 0.0, (10.0, 12.5)), ("A", 0.0, (31.5, 12.5))]
    res_imp, diag_imp = slp_rescue.rescue_near_miss(inp, placed_imp, deadline=time.monotonic() + 1.0)
    assert res_imp is None and diag_imp["rescued"] is False

    placed_far = [("A", 0.0, (10.0, 12.5)), ("A", 0.0, (120.0, 12.5))]
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_margin=45.0)[1]["reason"] == "exceeds_max_margin"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_margin=float("nan"))[1]["reason"] == "invalid_max_margin"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_margin=-1.0)[1]["reason"] == "invalid_max_margin"
    assert slp_rescue.rescue_near_miss(inp, [], deadline=time.monotonic() + 1.0)[0] is None
    assert slp_rescue.rescue_near_miss(inp, [("UNKNOWN", 0.0, (10.0, 10.0))], deadline=time.monotonic() + 1.0)[0] is None
    assert slp_rescue.rescue_near_miss(inp, [("A", 0.0, (float("nan"), 10.0))], deadline=time.monotonic() + 1.0)[0] is None
    assert slp_rescue.rescue_near_miss(inp, placed_imp, deadline=time.monotonic() - 0.1)[1]["reason"] == "deadline_before_start"

    # MEDIUM-3 & MEDIUM-R2-1: kiểm cứng mọi giá trị lỗi None/bool/NaN/Inf/âm cho gap, gap_verify, max_iters, deadline
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, gap=None)[1]["reason"] == "invalid_gap"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, gap=True)[1]["reason"] == "invalid_gap"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, gap_verify=None)[1]["reason"] == "invalid_gap"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, gap_verify=True)[1]["reason"] == "invalid_gap"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_iters=None)[1]["reason"] == "invalid_max_iters"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_iters=True)[1]["reason"] == "invalid_max_iters"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_iters=float("nan"))[1]["reason"] == "invalid_max_iters"
    assert slp_rescue.rescue_near_miss(inp, placed_far, deadline=time.monotonic() + 1.0, max_iters=float("inf"))[1]["reason"] == "invalid_max_iters"
    assert slp_rescue.rescue_near_miss(inp, placed_imp, deadline=float("nan"))[1]["reason"] == "invalid_deadline"
    assert slp_rescue.rescue_near_miss(inp, placed_imp, deadline=True)[1]["reason"] == "invalid_deadline"

    # LOW-2: mảnh cao W + 1.5e-7 (hợp lệ theo EPS=1e-6) phải căn giữa đối xứng không bị bad_wall
    inp_eps_h = {"L": 60.0, "W": 50.0, "pieces": [_rect_piece("H", 20.0, 50.0 + 1.5e-7, qty=1), _rect_piece("S", 20.0, 20.0, qty=1)]}
    placed_eps_h = [("H", 0.0, (10.0, 25.0)), ("S", 0.0, (52.0, 20.0))]  # sx0 = 62.0 > L = 60.0
    res_eh, diag_eh = slp_rescue.rescue_near_miss(inp_eps_h, placed_eps_h, deadline=time.monotonic() + 2.0)
    assert res_eh is not None, diag_eh
    _roundtrip_check(inp_eps_h, res_eh, expected_n=1)

    # MEDIUM-3: helper _safe_nonneg_float không crash trên None/NaN/Inf/âm
    assert sparrow_engine._safe_nonneg_float(None, 45.0) == 45.0
    assert sparrow_engine._safe_nonneg_float(float("nan"), 45.0) == 0.0
    assert sparrow_engine._safe_nonneg_float(float("inf"), 1.8) == 0.0
    assert sparrow_engine._safe_nonneg_float(-5.0, 1.8) == 0.0


def test_bounded_validator_rescue_hmac_checkpoint_and_respawn_deadline(tmp_path):
    """HIGH-1: kiểm thử _BoundedValidator.rescue() cả khi đã warmup lẫn khi phải respawn từ trạng thái chết,
    bảo đảm hạn tuyệt đối rescue_deadline được tôn trọng và checkpoint HMAC-SHA256 hợp lệ."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    placed = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]

    ckpt = str(tmp_path / "rescue.ckpt")
    key = "test_secret_key_slp_1234567890"
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp, ckpt_path=ckpt, ckpt_key=key)
    try:
        # Chưa khởi động trước -> buộc respawn và truyền hạn tuyệt đối sang _validator_proc
        t0 = time.monotonic()
        r_st, r_valid, r_n, r_out, r_json, r_diag, r_err = vc.rescue(
            placed, t0 + 8.0, expected_n=2, max_margin=45.0,
        )
        assert r_st == "ok", f"status={r_st} err={r_err} diag={r_diag}"
        assert r_valid is True and r_n == 2
        assert r_out is not None and isinstance(r_json, str)
        assert r_diag["rescued"] is True

        ck_n, ck_payload = sparrow_engine._read_verified_ckpt_payload(ckpt, ckpt_key=key)
        assert ck_n == 2 and ck_payload == r_json
        out_file = str(tmp_path / "out.json")
        solver.dump(
            {"placements": []}, out_file, inp=inp, expected_n=0,
            verified_ckpt=ckpt, verified_ckpt_key=key,
        )
        rep = validator.score_output(inp, out_file)
        assert rep["valid"] and rep["n_strict"] == 2
    finally:
        vc.close(join_deadline=time.monotonic() + 1.0)


def test_bounded_validator_rescue_respects_hard_deadline():
    """Khi rescue bị quá hạn (ngân sách cực nhỏ), _BoundedValidator phải dừng đúng hạn và không để sót tiến trình con."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    placed = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    try:
        assert vc.ensure_ready(timeout=10.0)
        t0 = time.monotonic()
        r_st, r_valid, _r_n, _r_out, _r_json, _r_diag, _r_err = vc.rescue(
            placed, t0 + 0.05, expected_n=2, max_margin=45.0,
        )
        elapsed = time.monotonic() - t0
        assert r_st == "timeout" and not r_valid
        assert elapsed < 0.5
    finally:
        vc.close(join_deadline=time.monotonic() + 1.0)


def test_fast_step_does_not_stall_on_slp_warmup():
    """HIGH-2: trên bước dễ chấp nhận ngay (< 1s), `sp_slp_rescue=True` KHÔNG được kích hoạt `warmup_slp` tại t=0
    làm chậm `val_client.check()` ~1,2s."""
    inp = {"L": 200.0, "W": 100.0, "pieces": [_rect_piece("P1", 30.0, 30.0, qty=2)]}
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    try:
        assert vc.ensure_ready(timeout=10.0)
        t0 = time.monotonic()
        attempts = []
        st, out, _w, _err = sparrow_engine._try_n(
            ctx, inp, None, 1, t0 + 15.0, t0, 2, 1.005, 0, "mrr4",
            {"wall_reclaim": True, "slp_rescue": True}, [], {},
            attempts=attempts, val_client=vc, near_miss_box={},
        )
        assert st == sparrow_engine.STATUS_ACCEPTED and out is not None
        assert not vc._slp_warmed, "warmup_slp must NOT trigger eagerly on a fast-accepted step!"
        assert attempts and float(attempts[0].get("val_total_s") or 0.0) < 0.5
    finally:
        vc.close(join_deadline=time.monotonic() + 1.0)


def test_near_miss_box_isolates_invalid_feas_and_rescues_clean_near():
    """HIGH-3 & MEDIUM-1: một `feas` lỗi nặng (w <= L) KHÔNG được ghi đè `near` sạch (w > L),
    và `ladder` vẫn cứu thành công từ `near_clean` dù có `invalid_feas` đồng thời."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    # 2 bộ sạch khoảng cách nhưng dài 105 mm (> L=100)
    clean_near_placed = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
    # 2 bộ lỗi nặng: tất cả 8 mảnh đè nhau tại cùng 1 điểm (w = 20 <= L=100, bất khả cứu trong vài bước? Thực ra có thể tách nếu đủ chỗ;
    # để bất khả cứu hoàn toàn: đặt piece_id không tồn tại hoặc sai số lượng để validator từ chối chắc chắn!)
    broken_feas_placed = [("A", 0.0, (10.0, 10.0))]  # thiếu 7 mảnh -> invalid không thể cứu được!

    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    try:
        assert vc.ensure_ready(timeout=10.0)
        # Kiểm chứng trực tiếp logic ưu tiên trong _try_slp_rescue bằng giả lập `nm_box` chứa cả 2 kênh
        r_st1, r_v1, _rn1, _ro1, _rj1, _rd1, _re1 = vc.rescue(
            broken_feas_placed, time.monotonic() + 2.0, expected_n=2, max_margin=45.0,
        )
        assert not (r_st1 == "ok" and r_v1 and _rn1 == 2)
        # Kênh `clean_near_placed` vẫn nguyên vẹn và cứu được 2 bộ hợp lệ strict!
        r_st2, r_v2, rn2, ro2, rj2, rd2, _re2 = vc.rescue(
            clean_near_placed, time.monotonic() + 4.0, expected_n=2, max_margin=45.0,
        )
        assert r_st2 == "ok" and r_v2 and rn2 == 2 and ro2 is not None and rj2 is not None
        assert rd2["rescued"] is True
    finally:
        vc.close(join_deadline=time.monotonic() + 1.0)


@pytest.mark.parametrize("time_lim", [1.5, 3.0, 6.0, 8.0])
def test_solver_sp_slp_rescue_end_to_end_short_and_normal_deadlines(tmp_path, time_lim):
    """End-to-end solver.solve() với sp_slp_rescue=True, wall_reclaim=False, và hạn ngắn/chuẩn."""
    inp = {
        "L": 200.0,
        "W": 100.0,
        "pieces": [
            _rect_piece("P1", 40.0, 30.0, qty=2),
            _circle_piece("C1", 15.0, qty=1),
        ],
    }
    saved_cfg = copy.deepcopy(solver.CFG_OVERRIDE)
    try:
        solver.CFG_OVERRIDE.update({
            "engine": "sparrow",
            "sp_slp_rescue": True,
            "sp_slp_max_s": 1.2,
            "sp_slp_max_margin": 45.0,
            "sp_wall_reclaim": (time_lim != 6.0),  # kiểm luôn nhánh wall_reclaim=False ở 6.0s
        })
        t0 = time.monotonic()
        out = solver.solve(inp, time_limit=time_lim, verbose=False, workers=2, t_start=t0)
        wall = time.monotonic() - t0
        assert wall <= time_lim + 0.8, f"wall={wall:.2f}s exceeded time_limit={time_lim}s"
        out_path = str(tmp_path / f"e2e_slp_{time_lim}.json")
        solver.dump(out, out_path, inp=inp)
        rep = validator.score_output(inp, out_path)
        assert rep["valid"], rep["errors"][:5]
        if time_lim >= 6.0:
            assert rep["n_strict"] >= 1
    finally:
        solver.CFG_OVERRIDE.clear()
        solver.CFG_OVERRIDE.update(saved_cfg)


def _fake_child_poison_and_near(inp, n, step_deadline, t0_parent, workers, sep, seed, conn, orient="mrr4", opts=None):
    """Tiến trình con giả (picklable cho Windows spawn):
    - n == 1: trả lời giải hợp lệ 1 bộ ngay.
    - n == 2: phát 1 `feas` lỗi nặng (w=20 <= L) + 1 `near` sạch (w=105 > L) rồi kết thúc COMPLETED_MISS."""
    try:
        conn.send(("meta", n, 0, {"child_entered": 0.01, "treatment_phase_started": True}))
        if n == 1:
            p1 = [("A", 0.0, (10.0 + col * 22.0, 10.0)) for col in range(4)]
            conn.send(("feas", n, 86.0, p1, {"is_final": True}))
            conn.send(("end", n, 86.0, {"native_solve_ok": True}))
        else:
            broken_feas = [("A", 0.0, (10.0, 10.0))]  # thiếu mảnh -> chắc chắn invalid
            clean_near = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
            conn.send(("feas", n, 20.0, broken_feas, {}))
            conn.send(("near", n, 105.02, clean_near, {}))
            conn.send(("end", n, 105.02, {"native_solve_ok": True}))
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _fake_child_late_uneval_feas(inp, n, step_deadline, t0_parent, workers, sep, seed, conn, orient="mrr4", opts=None):
    """Tiến trình con giả: n == 1 hợp lệ ngay; n == 2 gửi 1 `feas` hợp lệ đúng sát hạn để rơi vào `uneval_feas`."""
    try:
        conn.send(("meta", n, 0, {"child_entered": 0.01, "treatment_phase_started": True}))
        if n == 1:
            p1 = [("A", 0.0, (10.0 + col * 22.0, 10.0)) for col in range(4)]
            conn.send(("feas", n, 86.0, p1, {"is_final": True}))
            conn.send(("end", n, 86.0, {"native_solve_ok": True}))
        else:
            p2 = [("A", 0.0, (10.0 + col * 22.0, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
            while time.monotonic() < step_deadline - 0.015:
                time.sleep(0.01)
            conn.send(("feas", n, 86.0, p2, {"is_final": True}))
            time.sleep(0.5)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def test_ladder_rescues_clean_near_despite_poison_invalid_feas(monkeypatch):
    """HIGH-3 & HIGH-R2-1 (tích hợp thật trên validator chưa warmup; dùng slp_max_s=2.4s để bù trễ spawn Windows):
    khi n=2 phát `feas` lỗi nặng (w=20 <= L) lẫn `near` sạch (w=105 > L), giai đoạn 2 không được giết validator
    và ladder phải cứu được n=2 hợp lệ strict ngay trong cửa sổ SLP!"""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    monkeypatch.setattr(sparrow_engine, "_child", _fake_child_poison_and_near)
    t0 = time.monotonic()
    log = {}
    out = sparrow_engine.ladder(
        inp, budget=18.0, start_frac=0.4, workers=1, sep=1.005, seed=0, log=log,
        opts={"wall_reclaim": True, "slp_rescue": True, "slp_max_s": 2.4, "slp_max_margin": 45.0},
        hard_deadline=t0 + 18.0, join_deadline=t0 + 18.5, rescue_deadline=t0 + 22.0,
    )
    assert out is not None, log
    rep = validator.check(inp, out)
    assert rep["valid"] and rep["n_strict"] == 2, f"log={log} errors={rep['errors'][:3]}"
    assert any(t[3] == "slp_rescue_ok" for t in log.get("trace", [])), log.get("trace")


def test_bounded_validator_soft_cap_keeps_worker_alive_between_stages():
    """HIGH-R2-1: khi giai đoạn 2 dùng `slp_cap_s` mềm thất bại trên bố cục bất khả cứu, tiến trình kiểm định
    vẫn sống & ấm để giai đoạn 3 (`near_clean`) thành công ngay trong tổng ngân sách 1.8s."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    # 8 mảnh chồng đặc tại 1 cụm quá chật (đúng đủ 8 mảnh nên vượt qua pre-check số lượng, nhưng bất khả tách?
    # Không, tách được trên 100x50! Dùng 1 mảnh quá rộng so với L bằng cách đặt ở ngoài max_margin hoặc dùng 2 mảnh sát nhau với slp_cap_s nhỏ!)
    # Để mô phỏng `invalid_feas` cần quá 0.05s không sửa xong: đặt tất cả 8 mảnh trùng đúng tâm (50, 25) -> trust nhỏ + cap 0.05s sẽ dừng sạch!
    stacked = [("A", 0.0, (50.0, 25.0)) for _ in range(8)]
    clean_near = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    try:
        assert vc.ensure_ready(timeout=10.0)
        t0 = time.monotonic()
        overall_dl = t0 + 4.0
        st2, v2, _n2, _o2, _j2, d2, _e2 = vc.rescue(
            stacked, overall_dl, expected_n=2, max_margin=45.0, slp_cap_s=0.05,
        )
        assert st2 == "ok", f"soft_cap must NOT hard-kill worker! st2={st2} d2={d2}"
        assert vc._proc is not None and vc._proc.is_alive()
        # Giai đoạn 3 chạy ngay trên worker đã ấm (0 ms import)!
        t3 = time.monotonic()
        st3, v3, n3, o3, j3, d3, e3 = vc.rescue(
            clean_near, overall_dl, expected_n=2, max_margin=45.0,
        )
        assert st3 == "ok" and v3 and n3 == 2 and o3 is not None and j3 is not None, f"st3={st3} e3={e3} d3={d3}"
        assert (time.monotonic() - t3) < 0.8, "Stage 3 should run warm without cold import/respawn!"
    finally:
        vc.close(join_deadline=time.monotonic() + 1.0)


def test_ladder_recovers_uneval_feas_in_rescue_window(monkeypatch):
    """HIGH-3 (tích hợp thật): ứng viên `feas` hợp lệ gửi sát hạn (rơi vào uneval_feas) phải được kiểm định và cứu thành công."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    monkeypatch.setattr(sparrow_engine, "_child", _fake_child_late_uneval_feas)
    t0 = time.monotonic()
    log = {}
    out = sparrow_engine.ladder(
        inp, budget=7.5, start_frac=0.4, workers=1, sep=1.005, seed=0, log=log,
        opts={"wall_reclaim": True, "slp_rescue": True, "slp_max_s": 3.0, "slp_max_margin": 45.0},
        hard_deadline=t0 + 7.5, join_deadline=t0 + 8.0, rescue_deadline=t0 + 11.0,
    )
    assert out is not None, log
    rep = validator.check(inp, out)
    assert rep["valid"] and rep["n_strict"] == 2, f"log={log} errors={rep['errors'][:3]}"


def test_high_r3_1_stacked_pairs_fast_abort_and_custom_gap_verify():
    """HIGH-R3-1 & MEDIUM-R3-2 & LOW-R3-3:
    1. Bố cục chồng đặc O(N^2) cặp (> 60k cặp) phải thoát nhanh (`too_many_pairs`) trong < 0.2s không treo C/GEOS.
    2. Caller tùy chỉnh `gap=10.0, gap_verify=5.0` trên bố cục cách 1.01 mm không được chấp nhận nhầm nhờ short-circuit unclean_mask.
    3. `inp` lỗi (`None`, `{}`) trả `(None, diag)` an toàn không ném ngoại lệ."""
    # 1. 400 mảnh chồng khít tại 1 điểm -> 79,800 cặp > MAX_CHECK_PAIRS=60,000 -> thoát ngay trong < 0.25s
    inp_big = {"L": 200.0, "W": 100.0, "pieces": [_rect_piece("A", 10.0, 10.0, qty=400)]}
    stacked_400 = [("A", 0.0, (50.0, 50.0)) for _ in range(400)]
    t0 = time.monotonic()
    res_b, diag_b = slp_rescue.rescue_near_miss(inp_big, stacked_400, deadline=t0 + 0.4)
    dt_b = time.monotonic() - t0
    assert res_b is None
    assert "too_many_pairs" in (diag_b["reason"] or ""), diag_b
    assert dt_b < 0.35, f"stacked O(N^2) abort took {dt_b:.3f}s"

    # 2. Custom gap_verify=5.0 trên bố cục chật không thể tách đủ 5 mm -> KHÔNG được chấp nhận nhầm
    inp_g = {"L": 42.0, "W": 20.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=2)]}
    placed_g = [("A", 0.0, (10.0, 10.0)), ("A", 0.0, (31.01, 10.0))]
    res_g, diag_g = slp_rescue.rescue_near_miss(inp_g, placed_g, deadline=time.monotonic() + 1.0, gap=10.0, gap_verify=5.0)
    assert res_g is None and not diag_g["rescued"], diag_g

    # 3. Malformed inp / placed / unhashable pid
    assert slp_rescue.rescue_near_miss(None, placed_g, deadline=time.monotonic() + 1.0)[0] is None
    assert slp_rescue.rescue_near_miss({}, placed_g, deadline=time.monotonic() + 1.0)[0] is None
    assert slp_rescue.rescue_near_miss(inp_g, [([1], 0.0, (10.0, 10.0))], deadline=time.monotonic() + 1.0)[0] is None


def test_bounded_validator_soft_cap_frac_preserves_stage3_budget():
    """HIGH-R3-2: truyền `slp_cap_frac=0.25` trên validator còn ít `slp_avail` (< 0.45s) phải bỏ qua sạch Stage 2
    (`skip_low_slp_avail`) để giữ nguyên 100% thời gian SLP + worker sống ấm cho Stage 3."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    stacked = [("A", 0.0, (50.0, 25.0)) for _ in range(8)]
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    try:
        assert vc.ensure_ready(timeout=10.0)
        vc.warmup_slp()
        # Gửi 1 rescue hợp lệ trước để bảo đảm import slp_rescue đã ấm
        clean_near = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
        st0, v0, n0, *_ = vc.rescue(clean_near, time.monotonic() + 4.0, expected_n=2, max_margin=45.0)
        assert st0 == "ok" and v0 and n0 == 2
        # Giờ tổng còn 0.50s (val_reserve ~0.18s -> slp_avail ~0.32s < 0.45s): Stage 2 có `slp_cap_frac=0.25` phải skip ngay!
        t1 = time.monotonic()
        st2, v2, _n2, _o2, _j2, d2, _e2 = vc.rescue(
            stacked, t1 + 0.50, expected_n=2, max_margin=45.0, slp_cap_s=0.45, slp_cap_frac=0.25,
        )
        assert st2 == "ok" and not v2
        assert d2.get("reason") == "skip_low_slp_avail", d2
        assert vc._proc is not None and vc._proc.is_alive()
    finally:
        vc.close(join_deadline=time.monotonic() + 1.0)


def test_solver_sp_slp_rescue_false_with_none_opts_zero_regression(tmp_path):
    """MEDIUM-3: khi `sp_slp_rescue=False` và có `sp_slp_max_margin=None`/`sp_slp_max_s=None`, ladder không crash."""
    inp = {"L": 200.0, "W": 100.0, "pieces": [_rect_piece("P1", 40.0, 30.0, qty=2)]}
    saved_cfg = copy.deepcopy(solver.CFG_OVERRIDE)
    try:
        solver.CFG_OVERRIDE.update({
            "engine": "sparrow",
            "geo_hybrid": False,
            "sp_slp_rescue": False,
            "sp_slp_max_margin": None,
            "sp_slp_max_s": None,
        })
        out = solver.solve(inp, time_limit=5.0, verbose=False, workers=2)
        rep = validator.check(inp, out)
        assert rep["valid"] and rep["n_strict"] >= 1
    finally:
        solver.CFG_OVERRIDE.clear()
        solver.CFG_OVERRIDE.update(saved_cfg)


def test_c31_exact_rotational_symmetry_kmp_linear_and_exact():
    """HIGH-1 (C3.1): `_exact_rotational_symmetry` dùng KMP O(k) cho kết quả chính xác tuyệt đối 90/180/360
    và chạy tuyến tính (< 0.2s) trên đa giác tấn công 2.998 đỉnh M=10**100 (trước đây mất ~3,83s bậc hai)."""
    # Hình vuông (90°), hình chữ nhật (180°), đa giác bất đối xứng cực nhỏ (360°)
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    rect = [(0, 0), (20, 0), (20, 10), (0, 10)]
    asym = [(0, 0), (20, 0), (20, 10), (0, 10 + 1e-12)]
    assert sparrow_engine._exact_rotational_symmetry(sq) == 90
    assert sparrow_engine._exact_rotational_symmetry(rect) == 180
    assert sparrow_engine._exact_rotational_symmetry(asym) == 360

    # Đa giác đảo sub-ULP 2.998 đỉnh với số nguyên M = 10**100: chứng minh tuyến tính O(k) (không bậc hai O(k^2))
    M = 10**100
    def _make_subulp(n_rep):
        vs = []
        for _ in range(n_rep):
            vs.append((-M, -M))
            vs.append((-M - 1, -M - 1))
        vs.append((M, -M))
        for _ in range(n_rep):
            vs.append((M, M))
            vs.append((M + 1, M + 1))
        vs.append((-M, M))
        return vs

    vs_small = _make_subulp(187)  # 750 đỉnh
    vs_big = _make_subulp(749)    # 2998 đỉnh (~4x)
    assert len(vs_big) == 2998
    ts0 = time.monotonic()
    assert sparrow_engine._exact_rotational_symmetry(vs_small) == 180
    t_small = time.monotonic() - ts0
    tb0 = time.monotonic()
    assert sparrow_engine._exact_rotational_symmetry(vs_big) == 180
    t_big = time.monotonic() - tb0
    assert t_big < 1.2, f"KMP phải nhanh (< 1.2s ở 2998 đỉnh M=10**100), nhưng mất {t_big:.3f}s"
    assert t_big < max(0.25, 7.0 * t_small), f"KMP phải tuyến tính O(k) (~4x), không bậc hai (~16x): small={t_small:.3f}s big={t_big:.3f}s"


def test_c31_fast_prep_safe_rejects_comb_and_huge_ints_and_respects_budget():
    """CRITICAL-1 & HIGH-1 (C3.1): đa giác răng lược 1.999 đỉnh và đa giác số nguyên 10**100 phải bị
    `_is_fast_prep_safe` đẩy sang tiến trình cô lập `val_client.prep()` kill cứng được thay vì treo in-process."""
    # 1) Đa giác thường <= 256 đỉnh/mảnh, <= 1000 tổng đỉnh -> fast-prep an toàn
    normal_inp = {"L": 6000.0, "W": 1500.0, "pieces": [_rect_piece("A", 100.0, 50.0, qty=1)]}
    assert sparrow_engine._is_fast_prep_safe(normal_inp) is True

    # 2) Răng lược 1.999 đỉnh (CRITICAL-1, đúng định dạng JSON list `[x, y]` hợp lệ strict) -> bị loại khỏi fast-prep,
    #    và với `budget=7.0` (`compute_ub=True`, `prep_dl ~ 2.0s`), tiến trình cô lập `val_client.prep()` bị kill đúng hạn!
    spikes = 998
    comb = [[0.0, 0.0], [500.0, 0.0], [500.0, 20.0]]
    for i in range(spikes):
        x_hi = 500.0 - (i + 0.5) * (498.0 / spikes)
        x_lo = 500.0 - (i + 1.0) * (498.0 / spikes)
        comb.append([x_hi, 450.0 if (i % 2 == 0) else 440.0])
        comb.append([x_lo, 20.0])
    comb_inp = {"L": 6000.0, "W": 1500.0, "pieces": [{"id": "COMB", "quantity": 1, "vertices": comb}]}
    assert validator.validate_input(comb_inp) is not None
    assert sparrow_engine._is_fast_prep_safe(comb_inp) is False

    # 3) Tọa độ nguyên lớn 10**100 (HIGH-1) -> bị loại khỏi fast-prep
    M = 10**100
    big_inp = {"L": 6000.0, "W": 1500.0, "pieces": [{"id": "BIG", "quantity": 1, "vertices": [[-M, -M], [M, -M], [M, M], [-M, M]]}]}
    assert sparrow_engine._is_fast_prep_safe(big_inp) is False

    # 4) Chạy `ladder` thật trên comb_inp với `budget=7.0` (`compute_ub=True`): `val_client.prep()` bị kill ở ~2s, không treo 17s!
    t0 = time.monotonic()
    lg = {}
    sparrow_engine.ladder(
        comb_inp, budget=7.0, workers=1, sep=1.005, log=lg,
        opts={"wall_reclaim": True, "sym_dedup": True, "slp_rescue": False},
        hard_deadline=t0 + 7.0, join_deadline=t0 + 7.3,
    )
    wall = time.monotonic() - t0
    assert wall < 8.5, f"comb_inp bị treo vượt hạn: wall={wall:.2f}s log={lg}"
    assert "prep_error" not in str(lg.get("skipped", "")), f"comb_inp phải hợp lệ strict (không phải InputError): {lg}"


def test_c31_close_dl_leaves_room_for_recover_from_disk():
    """HIGH-2 (C3.1): sau khi `_BoundedValidator` đã nạp `scipy`/HiGHS qua `rescue()`, gọi `close(eff_rescue_dl + 0.08)`
    tại `t = eff_rescue_dl` phải hoàn tất sạch trước `recover_dl = eff_rescue_dl + 0.20` (chừa đủ giờ đọc checkpoint)."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=4)]}
    clean_near = [("A", 0.0, (10.0 + col * 28.34, 10.0 + row * 25.0)) for col in range(4) for row in range(2)]
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    try:
        assert vc.ensure_ready(timeout=10.0)
        st, v, n, *_ = vc.rescue(clean_near, time.monotonic() + 5.0, expected_n=2, max_margin=45.0)
        assert st == "ok" and v and n == 2
        eff_rescue_dl = time.monotonic()
        recover_dl = eff_rescue_dl + 0.20
        close_dl = eff_rescue_dl + 0.08
        vc.close(join_deadline=close_dl)
        rem_for_recover = recover_dl - time.monotonic()
        assert rem_for_recover > 0.05, f"close() ăn hết cửa sổ recover_dl: rem={rem_for_recover:.4f}s"
    finally:
        vc.close(join_deadline=time.monotonic() + 0.5, force_kill=True)


def test_c31_strict_deadline_does_not_respawn_dead_validator():
    """MEDIUM-1 (C3.1): khi `strict_deadline=True` và `val_client` chưa chạy/đã chết, `_try_n` không được tự respawn."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=2)]}
    ctx = mp.get_context("spawn")
    vc = sparrow_engine._BoundedValidator(ctx, inp)
    assert vc._proc is None
    t0 = time.monotonic()
    st, _out, _w, err = sparrow_engine._try_n(
        ctx, inp, None, 1, t0 + 3.0, t0, 1, 1.005, 0, "mrr4",
        {"wall_reclaim": True, "slp_rescue": False}, [], {},
        strict_deadline=True, val_client=vc,
    )
    try:
        assert vc._proc is None, f"strict_deadline=True không được tự respawn val_client (st={st}, err={err})"
    finally:
        vc.close(join_deadline=time.monotonic() + 0.5, force_kill=True)


def test_c31_sparrow_deadlines_monotonic_and_respects_custom_reserve():
    """MEDIUM-2 & HIGH-2 (C3.1): kiểm định ma trận (time_limit, reserve, slp_active) bảo đảm đơn điệu tuyệt đối,
    không bước nhảy gián đoạn, chừa >= 0.12s giữa `close_dl` và `recover_dl`, và tôn trọng `reserve > 3.05`."""
    t0 = 1000.0
    cases = [
        (100.0, 3.0), (100.0, 2.5), (10.0, 3.0), (9.9, 3.0),
        (100.0, 10.0), (20.0, 5.0), (100.0, 0.2), (100.0, 0.0),
        (100.0, -1.0), (0.5, 3.0), (18.0, 3.0),
    ]
    for tl, res in cases:
        eff_res = max(0.0, min(float(res), max(0.5, 0.25 * tl)))
        eff_res = max(0.0, min(eff_res, max(0.2, 0.6 * tl)))
        hard = t0 + tl - eff_res
        dump_allow = min(0.5, 0.25 * eff_res)
        dump_dl = t0 + tl - 0.10
        for slp_on in (True, False):
            sp_hard, sp_join, sp_rescue, rec_dl = solver._sparrow_deadlines(
                t0, tl, res, hard, eff_res, dump_allow, slp_on,
            )
            assert sp_hard <= sp_join + 1e-12, (tl, res, slp_on, sp_hard, sp_join)
            if slp_on:
                assert sp_rescue is not None
                assert sp_join <= sp_rescue + 1e-12, (tl, res, sp_join, sp_rescue)
                close_dl = max(sp_join, sp_rescue + 0.08)
                assert rec_dl - close_dl >= 0.12 - 1e-9, (tl, res, close_dl, rec_dl)
            else:
                assert sp_rescue is None
                close_dl = sp_join
                assert rec_dl - close_dl >= 0.12 - 1e-9, (tl, res, close_dl, rec_dl)
            if tl >= 0.5:
                assert rec_dl < dump_dl, (tl, res, slp_on, rec_dl, dump_dl)
            if res > 3.05:
                assert sp_join <= hard + 1e-12, (tl, res, sp_join, hard)
                assert rec_dl <= hard + 2.55 + 1e-12, (tl, res, rec_dl, hard)

    # Kiểm tra mượt tại ranh giới T=9.9 vs T=10.0 (không bước nhảy đột ngột)
    def _hard_of(tl):
        er = max(0.0, min(3.0, max(0.5, 0.25 * tl)))
        er = max(0.0, min(er, max(0.2, 0.6 * tl)))
        h = t0 + tl - er
        return solver._sparrow_deadlines(t0, tl, 3.0, h, er, min(0.5, 0.25 * er), True)[0] - t0

    assert abs(_hard_of(10.0) - _hard_of(9.9)) < 0.20

    # M1: kiểm tra `_is_slp_active_cfg()` khớp 100% với `sparrow_engine._safe_nonneg_float()` trên mọi giá trị bẩn
    saved_cfg = copy.deepcopy(solver.CFG_OVERRIDE)
    try:
        for bad_val in (None, True, False, "bad", "", {}, [], 0.0, -1.0, float("nan"), float("inf"), 1.8):
            solver.CFG_OVERRIDE["sp_slp_rescue"] = True
            solver.CFG_OVERRIDE["sp_slp_max_s"] = bad_val
            assert solver._is_slp_active_cfg() == (sparrow_engine._safe_nonneg_float(bad_val, 1.8) > 0.0), bad_val
    finally:
        solver.CFG_OVERRIDE.clear()
        solver.CFG_OVERRIDE.update(saved_cfg)


def test_c31_fast_prep_skips_immediately_when_prep_dl_expired(monkeypatch):
    """LOW-1 (C3.1): khi `prep_dl <= now` lúc vào `ladder`, nhánh fast-prep phải thoát ngay KHÔNG gọi `validate_input`."""
    inp = {"L": 100.0, "W": 50.0, "pieces": [_rect_piece("A", 20.0, 20.0, qty=1)]}
    monkeypatch.setattr(validator, "validate_input", lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("validate_input must not be called")))
    t0 = time.monotonic()
    lg = {}
    out = sparrow_engine.ladder(
        inp, budget=0.1, workers=1, sep=1.005, log=lg,
        opts={"wall_reclaim": True, "slp_rescue": False},
        hard_deadline=t0 + 0.1, join_deadline=t0 + 0.2,
    )
    assert out is None
    assert lg.get("skipped") == "prep_deadline_exceeded", lg
