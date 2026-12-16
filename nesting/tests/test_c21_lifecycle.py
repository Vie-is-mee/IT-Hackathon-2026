"""Tests gia cố C2.1 (vòng đời tiến trình, bảo toàn incumbent, IPC không chặn, deadline cứng,
lọc góc vừa biên, đối xứng quay chính xác, kiểm độ rộng bao lồi, hợp đồng dump()).
"""
import json
import math
import multiprocessing as mp
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import solver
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


# ---------- 1. Bảo toàn Incumbent khi bước sau lỗi / crash / IPC hỏng ----------

def test_ladder_preserves_incumbent_when_next_attempt_raises(monkeypatch):
    """CRITICAL C2.1: nếu bước thử n+1 ném ngoại lệ bất ngờ (spawn/IPC/validate),
    ladder KHÔNG được ném ra ngoài hay trả None — phải trả nguyên vẹn incumbent đã nhận!"""
    sq = [[0.0, 0.0], [300.0, 0.0], [300.0, 200.0], [0.0, 200.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 10, "vertices": sq}]}  # UB=15
    good_out = {"placements": [{"sentinel": "incumbent_7"}]}
    calls = []

    def flaky_try(ctx, inp_, spec, n, step_dl, t0, workers, sep, seed, orient, opts, trace, wmin, **kw):
        calls.append(n)
        if len(calls) == 1:
            return sparrow_engine.STATUS_ACCEPTED, good_out, 3000.0, None
        raise BrokenPipeError("simulated IPC death on frontier attempt")

    monkeypatch.setattr(sparrow_engine, "_try_n", flaky_try)
    log = {}
    out = sparrow_engine.ladder(inp, budget=30.0, start_frac=0.5, log=log)
    assert out is good_out, (out, calls, log)
    assert log["n_best"] == calls[0]
    assert any(a["status"] == sparrow_engine.STATUS_IPC_ERROR for a in log["attempts"])


def test_ladder_ipc_error_does_not_switch_to_free_orientation(monkeypatch):
    """HIGH C2.1: lỗi hệ thống / IPC KHÔNG được kích hoạt fallback sang orient='free'."""
    sq = [[0.0, 0.0], [300.0, 0.0], [300.0, 200.0], [0.0, 200.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 10, "vertices": sq}]}
    seen_orients = []

    def ipc_fail_try(ctx, inp_, spec, n, step_dl, t0, workers, sep, seed, orient, opts, trace, wmin, **kw):
        seen_orients.append(orient)
        if len(seen_orients) == 1:
            return sparrow_engine.STATUS_ACCEPTED, {"placements": [{"ok": n}]}, 5900.0, None
        return sparrow_engine.STATUS_IPC_ERROR, None, None, "MemoryError: simulated OOM"

    monkeypatch.setattr(sparrow_engine, "_try_n", ipc_fail_try)
    log = {}
    out = sparrow_engine.ladder(inp, budget=30.0, start_frac=0.5, orient="mrr4", log=log)
    assert out == {"placements": [{"ok": 7}]}
    assert seen_orients == ["mrr4", "mrr4"]
    assert log["orient_used"] == "mrr4"


def test_ladder_soft_jump_ceiling_retried_when_adjacent(monkeypatch):
    """C2.1 §4.4: trần nhảy thất bại ở probe ngắn là gợi ý mềm — khi lo chạm ceiling - 1, phải thử lại!"""
    sq = [[0.0, 0.0], [300.0, 0.0], [300.0, 200.0], [0.0, 200.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 10, "vertices": sq}]}  # UB=15
    # start_frac=0.70 -> n0=10 thất bại ngắn (wmin=6100), lùi xuống 7 (ok, w=4500), nhảy 9 (ok, w=5800),
    # chạm lo+1 = 10 == jump_ceiling -> phải thử lại 10 với ngân sách frontier và ĐẠT 10!
    tried = []

    def soft_try(ctx, inp_, spec, n, step_dl, t0, workers, sep, seed, orient, opts, trace, wmin, **kw):
        tried.append((n, round(step_dl - time.monotonic(), 1)))
        if n == 10 and len(tried) == 1:
            wmin[10] = (6100.0, 1.0)
            return sparrow_engine.STATUS_DEADLINE, None, None, None
        if n <= 10:
            w = {7: 4500.0, 8: 5100.0, 9: 5800.0, 10: 5990.0}.get(n, 4000.0)
            return sparrow_engine.STATUS_ACCEPTED, {"placements": [{"n": n}]}, w, None
        wmin[n] = (6500.0, 2.0)
        return sparrow_engine.STATUS_DEADLINE, None, None, None

    monkeypatch.setattr(sparrow_engine, "_try_n", soft_try)
    log = {}
    out = sparrow_engine.ladder(inp, budget=60.0, start_frac=0.70, log=log)
    assert out == {"placements": [{"n": 10}]}, (out, tried)
    assert tried[0][0] == 10
    assert tried[1][0] <= 7  # bị chặn tối đa về mốc 50% (7) sau khi 70% trượt
    assert sum(1 for x in tried if x[0] == 10) >= 2


def test_ladder_exits_immediately_at_certified_area_ub(monkeypatch):
    """Thoát ngay khi lo == ub (cận trên diện tích gốc), không mở thêm lượt ub+1."""
    sq = [[0.0, 0.0], [1000.0, 0.0], [1000.0, 1500.0], [0.0, 1500.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 1, "vertices": sq}]}  # UB=6
    tried = []

    def full_try(ctx, inp_, spec, n, step_dl, t0, workers, sep, seed, orient, opts, trace, wmin, **kw):
        tried.append(n)
        return sparrow_engine.STATUS_ACCEPTED, {"placements": [{"n": n}]}, 1000.0 * n, None

    monkeypatch.setattr(sparrow_engine, "_try_n", full_try)
    log = {}
    out = sparrow_engine.ladder(inp, budget=30.0, start_frac=0.5, log=log)
    assert out == {"placements": [{"n": 6}]}
    assert max(tried) == 6


# ---------- 2. IPC không chặn khi con treo hoặc crash ngay ----------

def _hanging_child_payload(inp, n, step_deadline, t0, workers, sep, seed, conn, orient, opts):
    # Gửi 1 thông điệp meta rồi ngủ lâu -> kiểm tra coordinator tự cắt cứng đúng hạn bằng reader thread
    conn.send(("meta", n, 99, {"child_entered": 0.01, "configured_secs": 99}))
    time.sleep(60.0)


def _crashing_child(inp, n, step_deadline, t0, workers, sep, seed, conn, orient, opts):
    os._exit(139)  # mô phỏng native crash đột ngột không đóng pipe gọn


def test_try_n_enforces_deadline_on_hanging_child(monkeypatch):
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 1, "vertices": sq}]}
    from validator import validate_input
    spec = validate_input(inp)
    monkeypatch.setattr(sparrow_engine, "_child", _hanging_child_payload)
    ctx = mp.get_context("spawn")
    t0 = time.monotonic()
    trace, wmin, attempts = [], {}, []
    st, out, w_ok, err = sparrow_engine._try_n(
        ctx, inp, spec, 1, t0 + 1.8, t0, 1, 1.005, 0, "mrr4", {}, trace, wmin,
        attempts=attempts, hard_join_deadline=t0 + 2.5,
    )
    elapsed = time.monotonic() - t0
    assert st == sparrow_engine.STATUS_DEADLINE
    assert out is None
    assert elapsed < 3.5, f"coordinator bị treo quá lâu: {elapsed:.2f}s"
    assert len(attempts) == 1 and attempts[0]["kill_reason"] == "deadline"


def test_try_n_handles_abrupt_child_crash_cleanly(monkeypatch):
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 1, "vertices": sq}]}
    from validator import validate_input
    spec = validate_input(inp)
    monkeypatch.setattr(sparrow_engine, "_child", _crashing_child)
    ctx = mp.get_context("spawn")
    t0 = time.monotonic()
    trace, wmin, attempts = [], {}, []
    st, out, w_ok, err = sparrow_engine._try_n(
        ctx, inp, spec, 1, t0 + 5.0, t0, 1, 1.005, 0, "mrr4", {}, trace, wmin,
        attempts=attempts, hard_join_deadline=t0 + 6.0,
    )
    assert st == sparrow_engine.STATUS_CHILD_CRASH
    assert out is None
    assert len(attempts) == 1 and attempts[0]["exit_code"] == 139


# ---------- 3. Lọc góc vừa biên, đối xứng quay chính xác, độ rộng bao lồi, MAX_ITEMS tách rời ----------

def test_orientations_filters_infeasible_angles_only():
    """Mảnh 1600 x 300 trên tấm 6000 x 1500: chỉ 0° và 180° vừa, 90° và 270° bị lọc bỏ."""
    p = {"id": "long", "quantity": 1, "vertices": [[0, 0], [1600, 0], [1600, 300], [0, 300]]}
    angs = sparrow_engine.orientations(p, "mrr4", L=6000.0, W=1499.996)
    assert angs == [0.0, 180.0], angs


def test_orientations_exact_symmetry_dedup():
    """Khử đối xứng quay chính xác quanh trọng tâm diện tích:
    - Chữ nhật đối xứng 180° -> 2 góc [0, 90]
    - Hình vuông đối xứng 90° -> 1 góc [0]
    - Hình thang hơi lệch (KHÔNG đối xứng thật) -> giữ đủ 4 góc!"""
    rect = {"id": "R", "quantity": 1, "vertices": [[10, 20], [210, 20], [210, 100], [10, 100]]}
    sq = {"id": "Q", "quantity": 1, "vertices": [[0, 0], [100, 0], [100, 100], [0, 100]]}
    # Hình thang gần chữ nhật (lệch 0.5 mm ở 1 góc -> KHÔNG được coi là đối xứng!)
    near_rect = {"id": "NR", "quantity": 1, "vertices": [[0, 0], [200, 0], [199.5, 80], [0, 80]]}

    assert sparrow_engine.orientations(rect, "mrr4", sym_dedup=True) == [0.0, 90.0]
    assert sparrow_engine.orientations(sq, "mrr4", sym_dedup=True) == [0.0]
    assert len(sparrow_engine.orientations(near_rect, "mrr4", sym_dedup=True)) == 4
    # Mặc định sym_dedup=False giữ đủ 4 góc
    assert len(sparrow_engine.orientations(rect, "mrr4", sym_dedup=False)) == 4


def test_oversized_polygon_exact_W_height_detected_by_convex_hull_width():
    """Hình vuông 1500 x 1500 có độ rộng bao lồi nhỏ nhất = 1500 > W - 0.004 -> nhường C1 ngay."""
    sq_1500 = [[0.0, 0.0], [1500.0, 0.0], [1500.0, 1500.0], [0.0, 1500.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "BIG", "quantity": 1, "vertices": sq_1500}]}
    assert sparrow_engine._has_oversized_polygon(inp, sep=1.005, wall_reclaim=True) is True
    # Lục giác 45° vẫn có độ rộng bao lồi ~1442 < 1499.996 -> KHÔNG bị chặn nhầm
    obl = [[-255.0, -765.0], [765.0, -765.0], [765.0, 255.0], [255.0, 765.0], [-765.0, 765.0], [-765.0, -255.0]]
    inp_obl = {"L": 6000, "W": 1500, "pieces": [{"id": "O", "quantity": 1, "vertices": obl}]}
    assert sparrow_engine._has_oversized_polygon(inp_obl, sep=1.005, wall_reclaim=True) is False


def test_max_items_guard_decoupled_from_start_frac(monkeypatch):
    """Tăng start_frac=0.70 KHÔNG được làm kích hoạt sớm ngưỡng nhường MAX_ITEMS (gắn cố định 0.50*ub)."""
    # Tạo bài toán có per_set=10, UB=500 -> max_n = 300 >= 0.5*500 = 250 (nhưng 0.7*500*10 = 3500 > 3000!)
    sq = [[0.0, 0.0], [42.0, 0.0], [42.0, 42.0], [0.0, 42.0]]  # area=1764, per_set=10 => A_set=17640, UB=510
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 10, "vertices": sq}]}
    # max_n = 300 >= 255 (= int(0.5*510)) => KHÔNG được skip!
    tried = []

    def stop_first(ctx, inp_, spec, n, step_dl, t0, workers, sep, seed, orient, opts, trace, wmin, **kw):
        tried.append(n)
        return sparrow_engine.STATUS_ACCEPTED, {"placements": [{"n": n}]}, 5990.0, None

    monkeypatch.setattr(sparrow_engine, "_try_n", stop_first)
    log = {}
    out = sparrow_engine.ladder(inp, budget=10.0, start_frac=0.70, log=log)
    assert out is not None and "skipped" not in log
    assert tried[0] == 300  # bị kẹp tại max_n=300 thay vì bị skip sai


# ---------- 4. Hợp đồng dump() & sp_workers cap ----------

def test_dump_verifies_expected_n_and_uses_fallback(tmp_path):
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 50}]}
    good_2 = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]},
        {"set_id": 2, "piece_id": "C", "center": [200.0, 55.0]},
    ]}
    good_1 = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]},
    ]}
    out_path = tmp_path / "res.json"
    # Yêu cầu expected_n=2 nhưng truyền good_1 -> từ chối good_1, dùng fallback_out=good_2!
    solver.dump(good_1, str(out_path), inp, expected_n=2, fallback_out=good_2)
    rep = check(inp, load_json_strict(out_path.read_text(encoding="utf-8")))
    assert rep["valid"] and rep["n_strict"] == 2


def test_dump_does_not_crash_with_unconditional_replace_on_io_error(tmp_path):
    """Nếu thư mục đích không tồn tại, dump() phải ném RuntimeError sạch và không để file rác."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 50}]}
    bad_path = tmp_path / "missing_dir" / "out.json"
    with pytest.raises(RuntimeError):
        solver.dump({"placements": []}, str(bad_path), inp, expected_n=0)


def test_default_sp_workers_capped_at_8(monkeypatch):
    monkeypatch.setattr(solver, "_available_cpus", lambda: 64)
    old = dict(solver.CFG_OVERRIDE)
    try:
        solver.CFG_OVERRIDE.pop("sp_workers", None)
        assert solver._default_sp_workers(None) == 8
        assert solver._default_sp_workers(12) == 12
        assert solver._default_sp_workers(64) == 16  # không vượt trần 16 dù người gọi truyền 64
        monkeypatch.setattr(solver, "_available_cpus", lambda: 4)
        assert solver._default_sp_workers(12) == 4  # không vượt số CPU khả dụng
    finally:
        solver.CFG_OVERRIDE.clear()
        solver.CFG_OVERRIDE.update(old)


def test_solve_sparrow_logging_error_does_not_discard_incumbent(monkeypatch):
    """H4: lỗi json.dumps / stderr khi in log verbose KHÔNG được làm mất incumbent hợp lệ do ladder trả về."""
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 1, "vertices": sq}]}
    good = {"placements": [{"set_id": 1, "piece_id": "S", "vertices": sq}]}

    def fake_ladder(inp_, budget, start_frac, workers, sep, seed, log, orient, opts=None, **kw):
        log["unserializable"] = object()  # cố tình gây TypeError khi json.dumps(log)
        return good

    monkeypatch.setattr(sparrow_engine, "ladder", fake_ladder)
    res = solver._solve_sparrow(inp, time.monotonic() + 10.0, verbose=True, workers=2)
    assert res is good


def test_try_n_reader_start_failure_reaps_child(monkeypatch):
    """H3: nếu khởi tạo/start luồng reader ném lỗi, tiến trình con vẫn phải bị kill & reap sạch."""
    sq = [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0], [0.0, 100.0]]
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "S", "quantity": 1, "vertices": sq}]}
    from validator import validate_input
    spec = validate_input(inp)
    monkeypatch.setattr(sparrow_engine, "_child", _hanging_child_payload)

    real_thread = sparrow_engine.threading.Thread

    class BoomReaderThread:
        def __new__(cls, *a, **kw):
            tgt = kw.get("target")
            if getattr(tgt, "__name__", "") == "_reader":
                obj = object.__new__(cls)
                return obj
            return real_thread(*a, **kw)

        def start(self):
            raise RuntimeError("simulated thread limit")

        def join(self, *a, **kw):
            pass

    monkeypatch.setattr(sparrow_engine.threading, "Thread", BoomReaderThread)
    ctx = mp.get_context("spawn")
    t0 = time.monotonic()
    attempts = []
    st, out, w_ok, err = sparrow_engine._try_n(
        ctx, inp, spec, 1, t0 + 5.0, t0, 1, 1.005, 0, "mrr4", {}, [], {},
        attempts=attempts, hard_join_deadline=t0 + 6.0,
    )
    assert st == sparrow_engine.STATUS_IPC_ERROR
    assert out is None
    assert len(attempts) == 1 and attempts[0]["exit_code"] is not None  # con đã bị kill & reap!


# ---------- 5. Integration CLI thật với telemetry C2.1 & finish_pad ----------

@pytest.mark.slow
@pytest.mark.skipif(not _has_spyrrow(), reason="chưa cài spyrrow")
def test_cli_c21_telemetry_and_graceful_finish_pad(tmp_path):
    """Kiểm tra CLI thật với sp_finish_pad=3.0: phải có telemetry vòng đời đầy đủ và hoàn thành gọn trong hạn."""
    inp = load_json_strict((DATA / "set_000300.json").read_text(encoding="utf-8"))
    ip, op = tmp_path / "in.json", tmp_path / "out.json"
    ip.write_text(json.dumps(inp), encoding="utf-8")
    ov = json.dumps({"engine": "sparrow", "sp_finish_pad": 3.0})
    t0 = time.monotonic()
    r = subprocess.run(
        [sys.executable, "solver.py", str(ip), str(op), "--time", "22", "--workers", "2", "-v", "--override", ov],
        cwd=NEST, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    wall = time.monotonic() - t0
    assert r.returncode == 0, r.stderr[-1500:]
    out = load_json_strict(op.read_text(encoding="utf-8"))
    rep = check(inp, out)
    assert rep["valid"] and rep["n_strict"] >= 15, (rep["n_strict"], r.stderr[-1500:])
    assert wall < 24.0, wall
    sp_lines = [l for l in r.stderr.splitlines() if l.startswith("sparrow=")]
    assert sp_lines, r.stderr[-1000:]
    lg = json.loads(sp_lines[-1][len("sparrow="):])
    assert "attempts" in lg and len(lg["attempts"]) >= 2
    assert "ub_inflated_est" in lg
    # Ít nhất 1 attempt có đầy đủ mốc vòng đời
    a0 = lg["attempts"][0]
    assert a0["spawn_requested"] is not None and a0["child_entered"] is not None and a0["child_reaped"] is not None
    # Lượt frontier cuối với finish_pad=3.0 phải nhận 'end' gọn (COMPLETED_MISS) thay vì bị kill!
    last_att = lg["attempts"][-1]
    assert last_att["status"] in (sparrow_engine.STATUS_COMPLETED_MISS, sparrow_engine.STATUS_ACCEPTED, sparrow_engine.STATUS_SKIPPED), last_att


# ---------- 6. Kiểm định bổ sung cho các cơ chế gia cố C2.1 mới ----------

def test_dump_prefers_nonempty_fallback_over_empty_or_weaker_primary(tmp_path):
    """H1: khi `out` rỗng (expected_n=0) hoặc yếu hơn `fallback_out`, dump() phải xếp hạng và xuất bản mạnh hơn."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 50}]}
    good_2 = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]},
        {"set_id": 2, "piece_id": "C", "center": [200.0, 55.0]},
    ]}
    good_1 = {"placements": [{"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]}]}

    op1 = tmp_path / "empty_primary.json"
    solver.dump({"placements": []}, str(op1), inp, expected_n=0, fallback_out=good_2)
    rep1 = check(inp, load_json_strict(op1.read_text(encoding="utf-8")))
    assert rep1["valid"] and rep1["n_strict"] == 2

    op2 = tmp_path / "weaker_primary.json"
    solver.dump(good_1, str(op2), inp, expected_n=1, fallback_out=good_2)
    rep2 = check(inp, load_json_strict(op2.read_text(encoding="utf-8")))
    assert rep2["valid"] and rep2["n_strict"] == 2


def test_dump_hmac_checkpoint_recovery_and_corrupt_rejection(tmp_path):
    """H2: checkpoint HMAC hợp lệ được ưu tiên khôi phục; file bị sửa chữ ký hoặc hỏng UTF-8 bị từ chối sạch
    và KHÔNG làm mất quyền khôi phục từ RAM/fallback."""
    import hashlib
    import hmac as hmac_mod

    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 50}]}
    good_2 = {"placements": [
        {"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]},
        {"set_id": 2, "piece_id": "C", "center": [200.0, 55.0]},
    ]}
    good_1 = {"placements": [{"set_id": 1, "piece_id": "C", "center": [55.0, 55.0]}]}
    payload_2 = json.dumps(good_2, allow_nan=False)
    key = "a" * 64
    mac = hmac_mod.new(key.encode("utf-8"), payload_2.encode("utf-8"), hashlib.sha256).hexdigest()

    ck = tmp_path / "valid.ckpt"
    ck.write_text(f"{mac}\n{payload_2}", encoding="utf-8")
    op_ok = tmp_path / "from_ckpt.json"
    solver.dump({"placements": []}, str(op_ok), inp, expected_n=0, verified_ckpt=str(ck), verified_ckpt_key=key)
    rep_ok = check(inp, load_json_strict(op_ok.read_text(encoding="utf-8")))
    assert rep_ok["valid"] and rep_ok["n_strict"] == 2

    # Sửa 1 byte nhị phân không hợp lệ UTF-8 -> từ chối ckpt nhưng vẫn khôi phục tốt từ verified_json RAM!
    ck_bad = tmp_path / "corrupt.ckpt"
    ck_bad.write_bytes(b"\xff\xfe\x00\x80invalid_utf8\n" + payload_2.encode("utf-8"))
    op_mem = tmp_path / "from_mem.json"
    solver.dump(
        {"placements": []}, str(op_mem), inp, expected_n=0,
        verified_ckpt=str(ck_bad), verified_ckpt_key=key,
        verified_json=json.dumps(good_1), verified_json_n=1,
    )
    rep_mem = check(inp, load_json_strict(op_mem.read_text(encoding="utf-8")))
    assert rep_mem["valid"] and rep_mem["n_strict"] == 1


def test_orientations_exact_fraction_symmetry_rejects_tiny_notch():
    """Khử đối xứng hữu tỷ chính xác Fraction.from_float: sai lệch 1e-10 mm phải bị phát hiện (giữ đủ 4 góc)."""
    rect_exact = {"id": "E", "quantity": 1, "vertices": [[0.0, 0.0], [200.0, 0.0], [200.0, 100.0], [0.0, 100.0]]}
    rect_tiny = {"id": "T", "quantity": 1, "vertices": [[0.0, 0.0], [200.0, 0.0], [200.0 + 1e-10, 100.0], [0.0, 100.0]]}
    assert sparrow_engine.orientations(rect_exact, "mrr4", sym_dedup=True) == [0.0, 90.0]
    assert len(sparrow_engine.orientations(rect_tiny, "mrr4", sym_dedup=True)) == 4


def test_rotating_calipers_min_hull_width_matches_bruteforce():
    """Thuật toán kẹp quay O(m) phải khớp tuyệt đối với duyệt O(m^2) trên đa giác lồi/lõm bất kỳ."""
    import random
    from shapely.geometry import Polygon

    rng = random.Random(42)
    for _ in range(25):
        n_pts = rng.randint(4, 30)
        angs = sorted(rng.uniform(0, 2 * math.pi) for _ in range(n_pts))
        pts = [(rng.uniform(20, 400) * math.cos(a), rng.uniform(20, 400) * math.sin(a)) for a in angs]
        hull = list(Polygon(pts).convex_hull.exterior.coords)[:-1]
        # Brute-force reference
        bf = float("inf")
        m = len(hull)
        for i in range(m):
            x1, y1 = hull[i]
            x2, y2 = hull[(i + 1) % m]
            dx, dy = x2 - x1, y2 - y1
            el = math.hypot(dx, dy)
            if el < 1e-12:
                continue
            nx, ny = -dy / el, dx / el
            projs = [x * nx + y * ny for x, y in hull]
            bf = min(bf, max(projs) - min(projs))
        got = sparrow_engine._min_hull_width(pts)
        assert abs(got - bf) < 1e-9, (got, bf)


def test_c1_single_worker_uses_isolated_process_and_respects_deadline():
    """C1 fallback ngay cả khi workers=1 vẫn chạy tiến trình con cô lập qua Pipe và trả kết quả hợp lệ đúng hạn."""
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 80}]}
    old = dict(solver.CFG_OVERRIDE)
    try:
        solver.CFG_OVERRIDE["engine"] = "c1"
        t0 = time.monotonic()
        out = solver.solve(inp, time_limit=6.0, verbose=False, workers=1, t_start=t0)
        wall = time.monotonic() - t0
        rep = check(inp, out)
        assert rep["valid"] and rep["n_strict"] >= 1, rep
        assert wall < 8.0, wall
    finally:
        solver.CFG_OVERRIDE.clear()
        solver.CFG_OVERRIDE.update(old)
