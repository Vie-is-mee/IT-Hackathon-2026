"""E21 Fixed-n Frontier Replay (Giai đoạn 2A): đo cô lập từng biến độc lập ở CÙNG thời gian thực bên ngoài (wall-clock).

Quy chuẩn chống nhiễu (theo đặc tả đã duyệt với Codex):
  - Tách hoàn toàn khỏi ladder end-to-end (không chứa start_frac).
  - Mỗi tài khoản Kaggle đều chạy cùng nhánh đối chứng chung `ctrl_pad0` (C2.1 mặc định).
  - So sánh đúng đối chứng ghép cặp (`ref_arm` ghi rõ trong từng dòng JSONL):
      * Suite `timing`: `a1_pad4` so với `ctrl_pad0`; các nhánh `a2_pad4_e75`, `a3_pad4_e85`, `a4_pad4_et`
        so với `a1_pad4` (đối chứng cùng `finish_pad=4.0`, tránh lẫn hiệu ứng của `finish_pad`).
      * Suite `geom`: `b1_sym_dedup`, `b2_cont_samp_30`, `b3_poly_0005`, `b4_et_pad0` đều so với `ctrl_pad0`
        (mỗi nhánh chỉ thay đổi đúng 1 biến độc lập).
  - Tiền xử lý hình học (`_prep_pieces`) được cache 1 lần theo ca trước `t0` giống `prepped_cache` của production.
  - Tổng hợp chính thức áp dụng nguyên tắc **Intent-to-Treat tuyệt đối ngay từ phân bổ ngẫu nhiên**
    (`r["is_valid_experimental_obs"] == True`):
      * Duy nhất lỗi khởi động trình kiểm định chung theo ca (`VALIDATOR_NOT_READY`, xảy ra TRƯỚC khi chạm bất kỳ
        tham số hay dữ liệu điều trị nào) mới được loại khỏi mẫu số và cho phép thử lại (`MAX_INFRA_ATTEMPTS = 2`).
      * MỌI kết quả sau khi bắt đầu chạy nhánh `_try_n()` (`ACCEPTED`, `COMPLETED_MISS`, `DEADLINE`, `SKIPPED`,
        `IPC_ERROR`, `CHILD_CRASH`, `SYSTEM_ERROR`, `VAL_ERROR`, ...) đều GIỮ 100% trong mẫu số ITT chính
        (`is_valid_experimental_obs=True`, `is_retryable_infra=False`) -> triệt tiêu tuyệt đối mọi nguy cơ thiên vị
        chọn lọc/loại trừ phụ thuộc tham số điều trị (H2 vòng 28).
      * Mọi cờ chẩn đoán (`error_class`, `is_engine_failure`, `pipe_saw_ipc_err`, `treatment_phase_started`,
        `native_entry_state`, `had_validator_error`, `geom_feasibility_unknown`) đều được lưu đầy đủ để báo cáo
        thêm phân tích nhạy cảm sạch riêng biệt.
  - Thứ tự các nhánh được xáo trộn bằng hạt giống SHA-256 từ `(case, n_target, seed)` (bất biến với `--slice` và
    thứ tự liệt kê `--seeds`).
  - Số luồng `workers` được chuẩn hóa đúng bằng `solver._default_sp_workers()` giống đường production.
  - Đo từ lúc parent bắt đầu `_try_n` với `strict_deadline=True`; nghiệm xong kiểm định sau `wall_budget_s` không
    được tính `converted_strict`. Lưu ý: nhánh `ACCEPTED` dừng sớm ngay khi chuyển đổi, nên `min_real_w` chỉ so sánh
    trực tiếp toàn ngân sách trên các lượt không chuyển đổi (`min_real_w_censored=False`).
  - Ghi từng dòng JSONL vào `exp_out/<run_id>.jsonl` kèm `exp_fingerprint` (SHA-256 mã nguồn + phiên bản thư viện)
    và `input_sha256` từng ca; resume từ chối trộn nếu phát hiện bất kỳ sai khác phiên bản hoặc dữ liệu đầu vào nào.
"""
import argparse
import hashlib
import importlib.metadata
import json
import math
import multiprocessing as mp
import os
import platform
import random
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEST = HERE.parent
sys.path.insert(0, str(NEST))

import solver  # noqa: E402
import sparrow_engine  # noqa: E402
import validator  # noqa: E402

DATA = NEST.parent / "data" / "ITHackathon" / "train"

# 12 ca phân tầng đều trên dev3 (tách 0,0% fingerprint mảnh với holdout3) kèm mốc n_target đã hiệu chuẩn thực nghiệm
# quanh biên 6000 mm (đo scout sparrow 4s trên dev3) để mọi tài khoản chạy đúng cùng cặp (case, n_target).
DEV3_SCREEN12 = [
    ("set_000759.json", 7),
    ("set_000720.json", 9),
    ("set_000919.json", 12),
    ("set_000623.json", 14),
    ("set_000254.json", 15),
    ("set_000621.json", 16),
    ("set_000702.json", 18),
    ("set_000979.json", 20),
    ("set_000043.json", 24),
    ("set_000674.json", 28),
    ("set_000475.json", 32),
    ("set_000376.json", 37),
]

# 12 ca biên dao (6000–6149 mm trên C2.1 @ 100s, 100% thuộc dev3, 0% trùng holdout3) giúp tăng 2,5x độ nhạy thống kê cho E22
DEV3_FRONTIER12 = [
    ("set_000364.json", 12),
    ("set_000175.json", 16),
    ("set_000172.json", 18),
    ("set_000355.json", 19),
    ("set_000152.json", 20),
    ("set_000043.json", 23),
    ("set_000306.json", 23),
    ("set_000301.json", 27),
    ("set_000674.json", 28),
    ("set_000146.json", 29),
    ("set_000373.json", 34),
    ("set_000376.json", 37),
]

CASE_SETS = {
    "screen12": DEV3_SCREEN12,
    "frontier12": DEV3_FRONTIER12,
}

BASE_OPTS = {
    "wall_reclaim": bool(solver.DEFAULT_CFG["sp_wall_reclaim"]),
    "conc": list(solver.DEFAULT_CFG["sp_conc"]),
    "poly_simpl": 0.001,
    "finish_pad": 0.0,
    "sym_dedup": False,
    "early_termination": False,
}

# Mỗi phần tử: (arm_name, ref_arm, opts) — MỌI nhánh chỉ thay đổi ĐÚNG 1 biến độc lập so với `ref_arm` (M4).
SUITES = {
    "timing": [
        ("ctrl_pad0", None, dict(BASE_OPTS)),
        ("a1_pad4", "ctrl_pad0", dict(BASE_OPTS, finish_pad=4.0)),
        ("a2_pad4_e75", "a1_pad4", dict(BASE_OPTS, finish_pad=4.0, expl_frac=0.75)),
        ("a3_pad4_e85", "a1_pad4", dict(BASE_OPTS, finish_pad=4.0, expl_frac=0.85)),
        ("a4_pad4_et", "a1_pad4", dict(BASE_OPTS, finish_pad=4.0, early_termination=True)),
    ],
    "geom": [
        ("ctrl_pad0", None, dict(BASE_OPTS)),
        ("b1_sym_dedup", "ctrl_pad0", dict(BASE_OPTS, sym_dedup=True)),
        ("b2_cont_samp_30", "ctrl_pad0", dict(BASE_OPTS, n_container_samples=30)),
        ("b3_poly_0005", "ctrl_pad0", dict(BASE_OPTS, poly_simpl=0.0005)),
        ("b4_et_pad0", "ctrl_pad0", dict(BASE_OPTS, early_termination=True)),
    ],
    "samp": [
        ("ctrl_50_25", None, dict(BASE_OPTS)),
        ("s1_30_25", "ctrl_50_25", dict(BASE_OPTS, n_container_samples=30)),
        ("s2_30_15", "s1_30_25", dict(BASE_OPTS, n_container_samples=30, n_focussed_samples=15)),
        ("s3_25_15", "s2_30_15", dict(BASE_OPTS, n_container_samples=25, n_focussed_samples=15)),
        ("s4_20_15", "s3_25_15", dict(BASE_OPTS, n_container_samples=20, n_focussed_samples=15)),
    ],
    "geom2": [
        ("ctrl_geom", None, dict(BASE_OPTS)),
        ("g1_ps0005", "ctrl_geom", dict(BASE_OPTS, poly_simpl=0.0005)),
        ("g2_ps0002", "ctrl_geom", dict(BASE_OPTS, poly_simpl=0.0002)),
        ("g3_conc_none", "ctrl_geom", dict(BASE_OPTS, conc=None)),
        ("g4_ps0005_cnone", "g1_ps0005", dict(BASE_OPTS, poly_simpl=0.0005, conc=None)),
    ],
}

# Nguyên tắc Intent-to-Treat tuyệt đối ngay từ điểm phân bổ ngẫu nhiên (H2 vòng 28):
#   1. `INFRA_RETRY_STATUSES`: CHỈ `VALIDATOR_NOT_READY` (xảy ra ở trình kiểm định dùng chung của ca TRƯỚC khi
#      chạm bất kỳ tham số/hình học điều trị nào) mới được phép loại trừ và thử lại (tối đa `MAX_INFRA_ATTEMPTS = 2`).
#   2. Mọi kết cục từ `_try_n()` sau phân bổ đều giữ nguyên 100% trong mẫu số ITT chính (`is_valid_experimental_obs=True`,
#      `is_retryable_infra=False`); mọi lỗi động cơ/truyền tải/bỏ qua đều gắn cờ chẩn đoán cho phân tích nhạy cảm.
INFRA_RETRY_STATUSES = {"VALIDATOR_NOT_READY"}
MAX_INFRA_ATTEMPTS = 2
ENGINE_FAILURE_STATUSES = {
    sparrow_engine.STATUS_SYSTEM_ERROR,
    sparrow_engine.STATUS_CHILD_CRASH,
    sparrow_engine.STATUS_VAL_ERROR,
}
NON_GEOM_FAILURE_STATUSES = INFRA_RETRY_STATUSES


def _classify_error(st):
    if st == sparrow_engine.STATUS_SKIPPED:
        return "unexecuted_skipped"
    if st in INFRA_RETRY_STATUSES:
        return "infra_transient"
    if st == sparrow_engine.STATUS_SYSTEM_ERROR:
        return "engine_system"
    if st == sparrow_engine.STATUS_CHILD_CRASH:
        return "engine_crash"
    if st == sparrow_engine.STATUS_VAL_ERROR:
        return "validator_exception"
    if st == sparrow_engine.STATUS_INVALID:
        return "geometric_invalid"
    if st == sparrow_engine.STATUS_NATIVE_ERROR:
        return "native_orient"
    return "none"


def _compute_host_id():
    """Định danh phần cứng + cgroup/affinity đầy đủ hơn để chống trộn khác phân bổ CPU khi resume (M4)."""
    cpu_model = platform.processor() or ""
    if not cpu_model and os.path.exists("/proc/cpuinfo"):
        try:
            for ln in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.lower().startswith("model name") and ":" in ln:
                    cpu_model = ln.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
    aff = solver._available_cpus()
    cg = ""
    for p in ("/sys/fs/cgroup/cpu.max", "/sys/fs/cgroup/cpu/cpu.cfs_quota_us"):
        if os.path.exists(p):
            try:
                cg = Path(p).read_text(encoding="utf-8").strip().replace(" ", "/")
                break
            except OSError:
                pass
    return f"{platform.node()}|{platform.machine()}|{cpu_model[:48]}|aff{aff}|cpu{os.cpu_count()}|cg:{cg}"


def _file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _pkg_fingerprint(mod, dist_name):
    """Dấu vân tay đầy đủ của thư viện (version + metadata + SHA-256 wrapper và mọi nhị phân .pyd/.so trong gói, L2)."""
    ver = getattr(mod, "__version__", None)
    if not ver:
        try:
            ver = importlib.metadata.version(dist_name)
        except importlib.metadata.PackageNotFoundError:
            ver = None
    mod_file = getattr(mod, "__file__", None)
    bin_sha = _file_sha256(mod_file)[:24] if (mod_file and os.path.exists(mod_file)) else None
    native_hashes = {}
    if mod_file and os.path.exists(mod_file):
        pkg_dir = Path(mod_file).resolve().parent
        # Nếu là package (__init__.py) thì quét toàn bộ extension nhị phân .pyd/.so trong thư mục gói
        if Path(mod_file).name == "__init__.py":
            for ext in ("*.pyd", "*.so", "*.dylib"):
                for bp in sorted(pkg_dir.rglob(ext)):
                    native_hashes[str(bp.relative_to(pkg_dir)).replace("\\", "/")] = _file_sha256(bp)[:24]
    return {"version": ver, "file_sha256": bin_sha, "native_bins": native_hashes}


def compute_exp_fingerprint():
    """Dấu vân tay bất biến của phiên bản mã nguồn + môi trường thư viện (kèm hash nhị phân spyrrow)."""
    import shapely
    import spyrrow

    tracked = [
        NEST / "sparrow_engine.py",
        NEST / "solver.py",
        NEST / "validator.py",
        Path(__file__).resolve(),
    ]
    payload = {
        "python": list(sys.version_info[:3]),
        "spyrrow": _pkg_fingerprint(spyrrow, "spyrrow"),
        "shapely": _pkg_fingerprint(shapely, "shapely"),
        "files": {p.name: _file_sha256(p) for p in tracked},
    }
    raw = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24], payload


def run_one_arm(ctx, inp, spec, n_target, arm_name, ref_arm, opts, seed, native_seed, wall_budget, workers, workers_req,
                sep, orient, val_client=None, prepped=None, sym_angles_removed=None, sym_unrestricted_pieces=None,
                has_polygon=True, ref_opts=None, ckpt_key=None, prep_err=None, force_validator_not_ready=False):
    # H2: xử lý lỗi tiền xử lý ĐÃ BIẾT (`prep_err`) TRƯỚC khi gọi `ensure_ready()` để lỗi phụ thuộc tham số điều trị
    # (vd timeout/crash ở `b1_sym_dedup` làm chết validator) KHÔNG BAO GIỜ bị biến thành `VALIDATOR_NOT_READY` thoát khỏi ITT!
    if prep_err is not None and not force_validator_not_ready:
        return {
            "arm": arm_name,
            "ref_arm": ref_arm,
            "seed": seed,
            "native_seed": int(native_seed),
            "n_target": n_target,
            "orient": orient,
            "wall_budget_s": wall_budget,
            "workers": workers,
            "workers_requested": workers_req,
            "sep": sep,
            "opts_json": json.dumps(opts, sort_keys=True),
            "arm_start_epoch_s": round(time.time(), 3),
            "wall_actual_s": 0.0,
            "decision_wall_s": 0.0,
            "teardown_s": 0.0,
            "status": sparrow_engine.STATUS_SYSTEM_ERROR,
            "error_class": "treatment_prep_error",
            "had_validator_error": False,
            "is_infra_error": False,
            "is_engine_failure": True,
            "is_retryable_infra": False,
            "post_accept_ipc_err": False,
            "post_outcome_ipc_err": False,
            "pre_treatment_ipc_err": False,
            "post_treatment_ipc_err": False,
            "is_valid_experimental_obs": True,
            "treatment_effective": False,
            "treatment_config_applied": False,
            "treatment_factor": None,
            "expl_mode": "native_total_time",
            "expl_frac_effective": None,
            "sym_dedup_potential_removed": int(sym_angles_removed) if sym_angles_removed is not None else None,
            "sym_dedup_applied_removed": 0 if sym_angles_removed is not None else None,
            "sym_unrestricted_pieces": int(sym_unrestricted_pieces) if sym_unrestricted_pieces is not None else None,
            "n_discrete_angles_total": None,
            "n_unrestricted_pieces": None,
            "has_polygon": bool(has_polygon),
            "treatment_phase_started": True,
            "native_entry_intent_confirmed": False,
            "native_activity_confirmed": False,
            "native_entry_state": "unreached",
            "native_started": False,
            "parent_terminated": False,
            "spontaneous_exit": False,
            "proven_feasible": False,
            "ckpt_recovered_feasible": False,
            "ckpt_recovery_io_err": False,
            "saw_unevaluated_feas": False,
            "geom_feasibility_unknown": False,
            "conversion_outcome_unambiguous": True,
            "validator_ready": True,
            "converted_strict": False,
            "converted_late": False,
            "val_timeout_unknown": False,
            "t_convert_s": None,
            "t_convert_raw_s": None,
            "val_s": None,
            "val_total_s": 0.0,
            "min_real_w": None,
            "min_real_w_raw": None,
            "min_real_w_all_raw": None,
            "native_min_w_raw": None,
            "n_w_suppressed": 0,
            "min_real_w_exact": False,
            "min_real_w_censored": True,
            "full_wall_observed": False,
            "pipe_drained": False,
            "drain_truncated": False,
            "pipe_clean_eof": False,
            "pipe_saw_ipc_err": False,
            "pipe_teardown_truncation": False,
            "miss_outcome": "censored:treatment_prep_error",
            "censor_reason": "treatment_prep_error",
            "w_accepted": None,
            "configured_secs": 0,
            "rem_at_child_enter_raw": None,
            "rem_before_pad_raw": None,
            "expl_secs": None,
            "cmpr_secs": None,
            "child_entered": None,
            "instance_ready": None,
            "solve_entry_intent_t": None,
            "solve_entered": None,
            "native_solve_entered_confirmed": False,
            "feas_observed_t": None,
            "feas_emitted_t": None,
            "emit_prep_s": None,
            "feas_received_raw_s": None,
            "last_feas_emitted_t": None,
            "last_feas_received_raw_s": None,
            "time_to_last_feas_s": None,
            "child_spawn_s": None,
            "spawn_overhead_s": None,
            "native_solve_s": None,
            "native_exposure_s": None,
            "unconfirmed_intent_elapsed_s": None,
            "native_exposure_child_s": None,
            "post_solve_emit_s": None,
            "native_exposure_to_feas_s": None,
            "ipc_transfer_s": None,
            "native_completed": False,
            "saw_final_event": False,
            "returned_sol_emitted": False,
            "first_expl_feas": None,
            "first_cmpr_feas": None,
            "solve_returned": None,
            "child_reaped": None,
            "exit_code": None,
            "kill_reason": "treatment_prep_error",
            "n_feas_events": 0,
            "n_invalid_rejected": 0,
            "n_validator_errors": 0,
            "err": str(prep_err),
        }
    # Đảm bảo tiến trình kiểm định đã sẵn sàng TRƯỚC mốc t0 (1 lần/attempt để tuân thủ đúng giới hạn MAX_INFRA_ATTEMPTS, L1)
    # H1: đồng thời đảm bảo `prepped` đã có sẵn — KHÔNG BAO GIỜ để tiền xử lý lọt vào ngân sách con!
    if force_validator_not_ready or (val_client is not None and not bool(val_client.ensure_ready(timeout=15.0))) or prepped is None:
        if val_client is not None:
            val_client.close(join_deadline=time.monotonic(), force_kill=True)
        return {
                "arm": arm_name,
                "ref_arm": ref_arm,
                "seed": seed,
                "native_seed": int(native_seed),
                "n_target": n_target,
                "orient": orient,
                "wall_budget_s": wall_budget,
                "workers": workers,
                "workers_requested": workers_req,
                "sep": sep,
                "opts_json": json.dumps(opts, sort_keys=True),
                "arm_start_epoch_s": round(time.time(), 3),
                "wall_actual_s": 0.0,
                "decision_wall_s": 0.0,
                "teardown_s": 0.0,
                "status": "VALIDATOR_NOT_READY",
                "error_class": "infra_transient",
                "had_validator_error": False,
                "is_infra_error": True,
                "is_engine_failure": False,
                "is_retryable_infra": True,
                "post_accept_ipc_err": False,
                "post_outcome_ipc_err": False,
                "pre_treatment_ipc_err": False,
                "post_treatment_ipc_err": False,
                "is_valid_experimental_obs": False,
                "treatment_effective": False,
                "treatment_config_applied": False,
                "treatment_factor": None,
                "expl_mode": "native_total_time",
                "expl_frac_effective": None,
                "sym_dedup_potential_removed": int(sym_angles_removed) if sym_angles_removed is not None else None,
                "sym_dedup_applied_removed": 0 if sym_angles_removed is not None else None,
                "sym_unrestricted_pieces": int(sym_unrestricted_pieces) if sym_unrestricted_pieces is not None else None,
                "n_discrete_angles_total": None,
                "n_unrestricted_pieces": None,
                "has_polygon": bool(has_polygon),
                "treatment_phase_started": False,
                "native_entry_intent_confirmed": False,
                "native_activity_confirmed": False,
                "native_entry_state": "unreached",
                "native_started": False,
                "parent_terminated": False,
                "spontaneous_exit": False,
                "proven_feasible": False,
                "ckpt_recovered_feasible": False,
                "ckpt_recovery_io_err": False,
                "saw_unevaluated_feas": False,
                "geom_feasibility_unknown": False,
                "conversion_outcome_unambiguous": False,
                "validator_ready": False,
                "converted_strict": False,
                "converted_late": False,
                "val_timeout_unknown": False,
                "t_convert_s": None,
                "t_convert_raw_s": None,
                "val_s": None,
                "val_total_s": 0.0,
                "min_real_w": None,
                "min_real_w_raw": None,
                "min_real_w_all_raw": None,
                "native_min_w_raw": None,
                "n_w_suppressed": 0,
                "min_real_w_exact": False,
                "min_real_w_censored": True,
                "full_wall_observed": False,
                "pipe_drained": False,
                "drain_truncated": False,
                "pipe_clean_eof": False,
                "pipe_saw_ipc_err": False,
                "pipe_teardown_truncation": False,
                "miss_outcome": "censored:validator_not_ready",
                "censor_reason": "validator_not_ready",
                "w_accepted": None,
                "configured_secs": 0,
                "rem_at_child_enter_raw": None,
                "rem_before_pad_raw": None,
                "expl_secs": None,
                "cmpr_secs": None,
                "child_entered": None,
                "instance_ready": None,
                "solve_entry_intent_t": None,
                "solve_entered": None,
                "native_solve_entered_confirmed": False,
                "feas_observed_t": None,
                "feas_emitted_t": None,
                "emit_prep_s": None,
                "feas_received_raw_s": None,
                "last_feas_emitted_t": None,
                "last_feas_received_raw_s": None,
                "time_to_last_feas_s": None,
                "child_spawn_s": None,
                "spawn_overhead_s": None,
                "native_solve_s": None,
                "native_exposure_s": None,
                "unconfirmed_intent_elapsed_s": None,
                "native_exposure_child_s": None,
                "post_solve_emit_s": None,
                "native_exposure_to_feas_s": None,
                "ipc_transfer_s": None,
                "native_completed": False,
                "saw_final_event": False,
                "returned_sol_emitted": False,
                "first_expl_feas": None,
                "first_cmpr_feas": None,
                "solve_returned": None,
                "child_reaped": None,
                "exit_code": None,
                "kill_reason": "validator_not_ready",
                "n_feas_events": 0,
                "n_invalid_rejected": 0,
                "n_validator_errors": 0,
                "err": "validator_ensure_ready_failed",
            }
    # Mỗi nhánh dùng 1 file checkpoint riêng biệt (UUID mới hoàn toàn) để lỗi dọn file không bao giờ nhiễm nhánh sau (H2)
    arm_ckpt = str(Path(tempfile.gettempdir()) / f"e21_arm_{os.getpid()}_{uuid.uuid4().hex[:12]}.json")
    run_opts = dict(opts, _prepped=prepped) if prepped is not None else dict(opts)
    # L2: đóng dấu `arm_start_epoch_s` ngay sát `t0` SAU khi hoàn tất chuẩn bị validator để neo chính xác khung đo tải máy
    arm_start_epoch_s = round(time.time(), 3)
    t0 = time.monotonic()
    step_dl = t0 + wall_budget
    trace, wmin, wmin_raw, attempts = [], {}, {}, []
    ckpt_recovered_feasible = False
    ckpt_recovery_io_err = False
    try:
        try:
            st, out, w_ok, err = sparrow_engine._try_n(
                ctx, inp, spec, n_target, step_dl, t0, workers, sep, int(native_seed), orient, run_opts, trace, wmin,
                attempts=attempts, hard_join_deadline=step_dl + 1.0, wmin_raw=wmin_raw, strict_deadline=True,
                val_client=val_client, ckpt_path=arm_ckpt,
            )
        except Exception as e:
            # H1: bảo vệ ngang hàng `_safe_try()` production — ngoại lệ coordinator không bao giờ làm sập toàn phiên E21!
            st, out, w_ok, err = sparrow_engine.STATUS_IPC_ERROR, None, None, f"coordinator_exc:{type(e).__name__}: {e}"
            if not attempts:
                attempts.append({"status": st, "kill_reason": f"coordinator_exc:{type(e).__name__}"})
        # Ghi nhận wall_actual TRƯỚC khi kiểm/dọn checkpoint để tránh nhiễu I/O phụ thuộc kết quả (L1)
        wall_actual = time.monotonic() - t0
        # H2/L1: trước khi xóa checkpoint đĩa, xác thực HMAC xem validator đã kịp ghi nghiệm hợp lệ đạt n_target
        # trước khi quá hạn RPC hay chưa, đồng thời ghi nhận riêng nếu gặp lỗi I/O đọc checkpoint (`None`).
        if st != sparrow_engine.STATUS_ACCEPTED:
            ckpt_n = sparrow_engine._disk_ckpt_n(arm_ckpt, ckpt_key=ckpt_key)
            if ckpt_n is None:
                ckpt_recovery_io_err = True
            elif ckpt_n == n_target:
                ckpt_recovered_feasible = True
    finally:
        if not ckpt_recovery_io_err:
            try:
                os.remove(arm_ckpt)
            except OSError:
                pass
    att = attempts[-1] if attempts else {}
    accepted_any = (st == sparrow_engine.STATUS_ACCEPTED and out is not None)
    t_conv_raw = att.get("final_received_raw") if (accepted_any or att.get("late_valid")) else None
    if accepted_any and t_conv_raw is None:
        t_conv_raw = wall_actual
    converted_within = bool(accepted_any and t_conv_raw is not None and t_conv_raw <= wall_budget)
    converted_late = bool(att.get("late_valid") or (accepted_any and t_conv_raw is not None and t_conv_raw > wall_budget))
    val_timeout_unknown = bool(att.get("val_timeout_unknown", False))
    # min_real_w_raw chỉ lấy từ các quan sát có dấu thời gian nhận thực tế <= step_deadline (không rò rỉ sau hạn)
    w_cands = []
    for cand in (
        w_ok if converted_within else None,
        att.get("min_real_w_raw"),
        wmin_raw.get(n_target),
    ):
        if cand is not None:
            fv = float(cand)
            if math.isfinite(fv):
                w_cands.append(fv)
    min_w_raw = min(w_cands) if w_cands else None
    w_acc = float(w_ok) if (converted_within and w_ok is not None and math.isfinite(float(w_ok))) else None
    pipe_drained = bool(att.get("pipe_drained", False))
    drain_truncated = bool(att.get("drain_truncated", False))
    pipe_clean_eof = bool(att.get("pipe_clean_eof", False))
    # Trung thực tuyệt đối (H3): chỉ `COMPLETED_MISS` có min_real_w xác nhận chính xác toàn bộ quá trình tìm kiếm;
    # lượt bị kill tại deadline có `full_wall_observed = True` (khi thoát clean EOF) nhưng vẫn là ảnh chụp cắt tại hạn.
    full_wall_observed = bool(
        st == sparrow_engine.STATUS_DEADLINE
        and att.get("kill_reason") == "deadline"
        and pipe_clean_eof
    )
    # M3: chỉ xác nhận `min_real_w_exact=True` khi COMPLETED_MISS và không bị lọc bỏ cải thiện dưới ngưỡng
    # (hoặc `min_real_w_raw` đã khớp `native_min_w_raw` nguyên bản không bị lọc).
    native_min_w_r = att.get("native_min_w_raw")
    min_real_w_exact = bool(
        st == sparrow_engine.STATUS_COMPLETED_MISS
        and min_w_raw is not None
        and (
            int(att.get("n_w_suppressed", 0)) == 0
            or (native_min_w_r is not None and min_w_raw <= float(native_min_w_r) + 1e-9)
        )
    )
    had_val_err = bool(att.get("had_validator_error", False))
    pipe_ipc_err = bool(att.get("pipe_saw_ipc_err", False))
    pipe_teardown_trunc = bool(att.get("pipe_teardown_truncation", False))
    # H2 (vòng 24): giới hạn nghiêm ngặt loại trừ hạ tầng CHỈ cho các sự cố xảy ra TRƯỚC khi bắt đầu
    # giai đoạn áp dụng tham số điều trị (`treatment_phase_started` tại đầu `_child` trước `_make_inst()`):
    # - `stalled_unexecuted`: chỉ loại khi con thậm chí CHƯA bước vào giai đoạn khởi tạo điều trị (kẹt spawn/import).
    # - `infra_startup_skip`: chỉ loại `SKIPPED` khi thời gian còn lại TẠI ĐẦU `_child` (`rem_at_child_enter`,
    #   đo TRƯỚC `_make_inst()` và TRƯỚC khi trừ `finish_pad`) đã `< 1.0s`.
    treatment_phase_started = bool(
        att.get("treatment_phase_started", False)
        or att.get("native_entry_intent_confirmed", False)
        or att.get("native_activity_confirmed", False)
        or att.get("solve_returned") is not None
    )
    native_entry_intent = bool(
        (att.get("configured_secs") or 0) >= 1
        and (att.get("native_entry_intent_confirmed") or att.get("native_activity_confirmed") or att.get("solve_returned") is not None)
    )
    native_activity = bool(att.get("native_activity_confirmed", False))
    native_entry_state = "confirmed" if native_activity else ("intent_only" if native_entry_intent else "unreached")
    native_started = native_activity
    stalled_unexecuted = (st == sparrow_engine.STATUS_DEADLINE and not treatment_phase_started)

    proven_feasible = bool(converted_within or converted_late or ckpt_recovered_feasible)
    saw_uneval_feas = bool(att.get("saw_unevaluated_feas", False))
    # M1: tôn trọng phân xử trình tự thời gian của `sparrow_engine._try_n()` — nếu động cơ đã xác nhận
    # `STATUS_IPC_ERROR` xảy ra TRƯỚC khóa timeout thì KHÔNG bật `timeout_locked` để giữ đúng `is_infra_error=True`.
    timeout_locked = bool(
        st != sparrow_engine.STATUS_IPC_ERROR
        and (
            converted_late
            or val_timeout_unknown
            or saw_uneval_feas
            or att.get("kill_reason") in ("val_overtime", "val_timeout", "deadline_val_guard", "deadline_unevaluated_feas")
        )
    )
    # M4: dùng giá trị float nguyên bản chưa làm tròn để tránh 0.9996s bị làm tròn thành 1.000s
    rem_at_enter = att.get("rem_at_child_enter_raw")
    if rem_at_enter is None:
        rem_at_enter = att.get("rem_at_child_enter")
    rem_before_pad = att.get("rem_before_pad_raw")
    if rem_before_pad is None:
        rem_before_pad = att.get("rem_before_pad")
    infra_startup_skip = bool(
        st == sparrow_engine.STATUS_SKIPPED
        and (
            (not treatment_phase_started and (rem_before_pad is None or float(rem_before_pad) < 1.0))
            or (rem_at_enter is not None and float(rem_at_enter) < 1.0)
        )
    )
    # H2 (vòng 28): Intent-to-Treat TUYỆT ĐỐI từ điểm phân bổ ngẫu nhiên!
    # Một khi nhánh đã vượt qua `val_client.ensure_ready()` (thuần tiền-điều-trị) và bước vào `_try_n()`,
    # MỌI kết cục đều giữ nguyên trong mẫu số ITT chính (`is_valid_experimental_obs = True`, `is_retryable_infra = False`),
    # tuyệt đối không có loại trừ hay retry chọn lọc phụ thuộc kết cục/tham số; mọi sự cố hạ tầng/động cơ được gắn cờ riêng
    # (`is_infra_error`, `is_engine_failure`, `post_treatment_ipc_err`, `error_class`) để báo cáo phân tích nhạy cảm!
    is_engine_failure = bool((not converted_within) and (st in ENGINE_FAILURE_STATUSES))
    # M2: tách rạch ròi theo đúng trình tự thời gian sự kiện
    post_accept_ipc_err = bool(converted_within and pipe_ipc_err)
    post_outcome_ipc_err = bool((converted_within or timeout_locked or is_engine_failure) and pipe_ipc_err)
    effective_pre_outcome_ipc = bool(pipe_ipc_err and not converted_within and not timeout_locked and not is_engine_failure)
    pre_treatment_ipc_err = bool(
        (not treatment_phase_started)
        and (not converted_within)
        and (not timeout_locked)
        and (not is_engine_failure)
        and (st == sparrow_engine.STATUS_IPC_ERROR or effective_pre_outcome_ipc)
    )
    post_treatment_ipc_err = bool(
        treatment_phase_started
        and (not converted_within)
        and (not timeout_locked)
        and (not is_engine_failure)
        and (st == sparrow_engine.STATUS_IPC_ERROR or effective_pre_outcome_ipc)
    )
    is_retryable_infra = False
    is_infra_err = bool(
        (not converted_within)
        and (not timeout_locked)
        and (st == sparrow_engine.STATUS_IPC_ERROR or infra_startup_skip or stalled_unexecuted or effective_pre_outcome_ipc)
    )
    if stalled_unexecuted:
        err_class = "unexecuted_stall"
    elif pre_treatment_ipc_err:
        err_class = "pre_treatment_ipc"
    elif post_treatment_ipc_err:
        err_class = "post_treatment_ipc"
    elif st == sparrow_engine.STATUS_SKIPPED:
        err_class = "startup_skip" if infra_startup_skip else "treatment_pad_or_build_skip"
    elif had_val_err and st not in INFRA_RETRY_STATUSES:
        err_class = "validator_exception"
    else:
        err_class = _classify_error(st)
    is_valid_obs = True
    # M1/M2/L1: bất định hình học gồm cả `val_timeout_unknown`, `saw_uneval_feas`, lỗi validator chưa được phục hồi
    # (`had_val_err` / `STATUS_VAL_ERROR`) và lỗi I/O đọc checkpoint phục hồi (`ckpt_recovery_io_err`).
    geom_feasibility_unknown = bool(
        (not proven_feasible)
        and (
            val_timeout_unknown
            or saw_uneval_feas
            or had_val_err
            or st == sparrow_engine.STATUS_VAL_ERROR
            or ckpt_recovery_io_err
            or att.get("kill_reason") in ("deadline_val_guard", "deadline_unevaluated_feas")
        )
    )
    # M3/M4: tách rõ chế độ thời lượng (`expl_mode`: explicit split vs native total_computation_time vì spyrrow không
    # xuất chia pha nội bộ ở chế độ mặc định) và chỉ kết luận đơn nhánh `treatment_effective` nơi kiểm chứng trực tiếp được.
    diff_keys = []
    if ref_opts is not None:
        all_k = sorted(set(opts) | set(ref_opts))
        diff_keys = [k for k in all_k if opts.get(k) != ref_opts.get(k)]
    treatment_factor = diff_keys[0] if len(diff_keys) == 1 else (",".join(diff_keys) if diff_keys else "control")
    cfg_secs = int(att.get("configured_secs") or 0)
    expl_s = att.get("expl_secs")
    cmpr_s = att.get("cmpr_secs")
    # L1: ở `configured_secs < 2`, `_make_cfg` chạy `total_computation_time=1` thay vì chia pha explicit
    expl_mode = "explicit" if (opts.get("expl_frac") is not None and cfg_secs >= 2) else "native_total_time"
    expl_frac_eff = round(float(expl_s) / cfg_secs, 4) if (cfg_secs >= 2 and expl_s is not None) else None
    # M3 (vòng 35): chỉ xác nhận `treatment_config_applied` khi đã có hoạt động native thực tế (`native_activity`),
    # tuyệt đối không đồng nhất `intent_only` (chưa xác nhận vào native) với việc đã áp dụng cấu hình điều trị!
    if not native_activity:
        treatment_config_applied = False
        treatment_effective = False
    elif treatment_factor == "control":
        treatment_config_applied = bool(cfg_secs >= 1)
        treatment_effective = treatment_config_applied
    elif treatment_factor == "sym_dedup":
        treatment_config_applied = True
        treatment_effective = (bool(sym_angles_removed > 0) if sym_angles_removed is not None else None)
    elif treatment_factor == "poly_simpl":
        # M3: `has_polygon=True` không chứng minh dung sai đơn giản hóa thực sự đổi đỉnh đa giác (vd hình chữ nhật) -> để None
        treatment_config_applied = bool(cfg_secs >= 1)
        treatment_effective = None
    elif treatment_factor == "expl_frac":
        treatment_config_applied = bool(cfg_secs >= 2 and expl_s is not None and cmpr_s is not None and expl_s >= 1 and cmpr_s >= 1)
        treatment_effective = None  # spyrrow không lộ chia pha mặc định trên ref_arm; đối chiếu cấu hình & hiệu ứng trực tiếp
    else:
        treatment_config_applied = bool(cfg_secs >= 1)
        treatment_effective = None  # đối chiếu trực tiếp cấu hình/thời lượng thực tế với cặp `ref_arm` khi tổng hợp
    # Tách bạch tuyệt đối giữa "chứng minh khả thi hình học" và "kết quả chuyển đổi trong ngân sách không mơ hồ"
    conversion_outcome_unambiguous = bool(
        is_valid_obs
        and (not geom_feasibility_unknown)
        and (st != sparrow_engine.STATUS_DEADLINE or pipe_clean_eof)
    )
    if st == sparrow_engine.STATUS_COMPLETED_MISS and min_w_raw is not None:
        miss_outcome = "completed_natural"
        min_real_w_censored = False
        censor_reason = None
    elif st == sparrow_engine.STATUS_COMPLETED_MISS:
        miss_outcome = "censored:completed_no_valid_height_w"
        min_real_w_censored = True
        censor_reason = "completed_no_valid_height_w"
    elif full_wall_observed:
        miss_outcome = "deadline_hit_snapshot"
        min_real_w_censored = True
        censor_reason = "deadline_kill_snapshot"
    else:
        if st == sparrow_engine.STATUS_DEADLINE and att.get("kill_reason") == "deadline" and not pipe_clean_eof:
            reason = "drain_truncated" if drain_truncated else "pipe_not_clean_eof"
        else:
            reason = att.get("kill_reason") or st
        miss_outcome = f"censored:{reason}"
        min_real_w_censored = True
        censor_reason = reason
    return {
        "arm": arm_name,
        "ref_arm": ref_arm,
        "seed": seed,
        "native_seed": int(native_seed),
        "n_target": n_target,
        "orient": orient,
        "wall_budget_s": wall_budget,
        "workers": workers,
        "workers_requested": workers_req,
        "sep": sep,
        "opts_json": json.dumps(opts, sort_keys=True),
        "arm_start_epoch_s": arm_start_epoch_s,
        "wall_actual_s": round(wall_actual, 3),
        "decision_wall_s": att.get("decision_wall_s"),
        "teardown_s": att.get("teardown_s"),
        "status": st,
        "error_class": err_class,
        "had_validator_error": had_val_err,
        "treatment_phase_started": treatment_phase_started,
        "native_entry_intent_confirmed": native_entry_intent,
        "native_activity_confirmed": native_activity,
        "native_entry_state": native_entry_state,
        "native_started": native_started,
        "parent_terminated": bool(att.get("parent_terminated", False)),
        "spontaneous_exit": bool(att.get("spontaneous_exit", False)),
        "is_infra_error": is_infra_err,
        "is_engine_failure": is_engine_failure,
        "is_retryable_infra": is_retryable_infra,
        "post_accept_ipc_err": post_accept_ipc_err,
        "post_outcome_ipc_err": post_outcome_ipc_err,
        "pre_treatment_ipc_err": pre_treatment_ipc_err,
        "post_treatment_ipc_err": post_treatment_ipc_err,
        "is_valid_experimental_obs": is_valid_obs,
        "treatment_effective": treatment_effective,
        "treatment_config_applied": treatment_config_applied,
        "treatment_factor": treatment_factor,
        "expl_mode": expl_mode,
        "expl_frac_effective": expl_frac_eff,
        "sym_dedup_potential_removed": int(sym_angles_removed) if sym_angles_removed is not None else None,
        # M3: chỉ ghi số góc khử thực tế khi cấu hình điều trị đã thực sự được áp dụng
        "sym_dedup_applied_removed": (
            (int(sym_angles_removed) if (opts.get("sym_dedup") and treatment_config_applied) else 0)
            if sym_angles_removed is not None else None
        ),
        "sym_unrestricted_pieces": int(sym_unrestricted_pieces) if sym_unrestricted_pieces is not None else None,
        "n_discrete_angles_total": (
            sum(len(x[5]) for x in prepped if x[5] is not None) if prepped is not None else None
        ),
        "n_unrestricted_pieces": (
            sum(1 for x in prepped if x[5] is None) if prepped is not None else None
        ),
        "has_polygon": bool(has_polygon),
        "proven_feasible": proven_feasible,
        "ckpt_recovered_feasible": ckpt_recovered_feasible,
        "ckpt_recovery_io_err": ckpt_recovery_io_err,
        "saw_unevaluated_feas": saw_uneval_feas,
        "geom_feasibility_unknown": geom_feasibility_unknown,
        "conversion_outcome_unambiguous": conversion_outcome_unambiguous,
        "validator_ready": True,
        "converted_strict": converted_within,
        "converted_late": converted_late,
        "val_timeout_unknown": val_timeout_unknown,
        "t_convert_s": round(t_conv_raw, 3) if t_conv_raw is not None else None,
        "t_convert_raw_s": t_conv_raw,
        "val_s": att.get("val_s"),
        "val_total_s": att.get("val_total_s", 0.0),
        "min_real_w": round(min_w_raw, 2) if min_w_raw is not None else None,
        "min_real_w_raw": min_w_raw,
        "min_real_w_all_raw": att.get("min_real_w_all_raw"),
        "native_min_w_raw": att.get("native_min_w_raw"),
        "n_w_suppressed": int(att.get("n_w_suppressed", 0)),
        "min_real_w_exact": min_real_w_exact,
        "min_real_w_censored": min_real_w_censored,
        "full_wall_observed": full_wall_observed,
        "pipe_drained": pipe_drained,
        "drain_truncated": drain_truncated,
        "pipe_clean_eof": pipe_clean_eof,
        "pipe_saw_ipc_err": pipe_ipc_err,
        "pipe_teardown_truncation": pipe_teardown_trunc,
        "miss_outcome": miss_outcome,
        "censor_reason": censor_reason,
        "w_accepted": round(w_acc, 2) if w_acc is not None else None,
        "configured_secs": att.get("configured_secs"),
        "rem_at_child_enter_raw": att.get("rem_at_child_enter_raw"),
        "rem_before_pad_raw": att.get("rem_before_pad_raw"),
        "expl_secs": att.get("expl_secs"),
        "cmpr_secs": att.get("cmpr_secs"),
        "child_entered": att.get("child_entered"),
        "instance_ready": att.get("instance_ready"),
        "solve_entry_intent_t": att.get("solve_entry_intent_t"),
        "solve_entered": att.get("solve_entered"),
        "native_solve_entered_confirmed": bool(att.get("native_solve_entered_confirmed", False)),
        "feas_observed_t": att.get("feas_observed_t"),
        "feas_emitted_t": att.get("feas_emitted_t"),
        "emit_prep_s": att.get("emit_prep_s"),
        "feas_received_raw_s": att.get("feas_received_raw"),
        "last_feas_emitted_t": att.get("last_feas_emitted_t"),
        "last_feas_received_raw_s": att.get("last_feas_received_raw"),
        "time_to_last_feas_s": att.get("time_to_last_feas_s"),
        "child_spawn_s": (
            round(att["child_entered"] - att["spawn_requested"], 3)
            if att.get("child_entered") is not None and att.get("spawn_requested") is not None
            else None
        ),
        "spawn_overhead_s": (
            round((att["solve_entered"] if att.get("solve_entered") is not None else att["solve_entry_intent_t"]) - att["spawn_requested"], 3)
            if (att.get("solve_entered") is not None or att.get("solve_entry_intent_t") is not None) and att.get("spawn_requested") is not None
            else None
        ),
        "native_solve_s": att.get("native_solve_s"),
        "native_exposure_s": att.get("native_exposure_s"),
        "unconfirmed_intent_elapsed_s": att.get("unconfirmed_intent_elapsed_s"),
        "native_exposure_child_s": att.get("native_exposure_child_s"),
        "post_solve_emit_s": att.get("post_solve_emit_s"),
        "native_exposure_to_feas_s": att.get("native_exposure_to_feas_s"),
        "ipc_transfer_s": att.get("ipc_transfer_s"),
        "native_completed": bool(att.get("native_completed", False)),
        "saw_final_event": bool(att.get("saw_final_event", False)),
        "returned_sol_emitted": bool(att.get("returned_sol_emitted", False)),
        "first_expl_feas": att.get("first_expl_feas"),
        "first_cmpr_feas": att.get("first_cmpr_feas"),
        "solve_returned": att.get("solve_returned"),
        "child_reaped": att.get("child_reaped"),
        "exit_code": att.get("exit_code"),
        "kill_reason": att.get("kill_reason"),
        "n_feas_events": att.get("n_feas_events"),
        "n_invalid_rejected": att.get("n_invalid_rejected"),
        "n_validator_errors": att.get("n_validator_errors", 0),
        "err": err,
    }


def _load_and_repair_resume(out_file, manifest_file, exp_fp, suite, wall_b, eff_workers, sep_v, orient, host_id,
                            case_hashes, sig_fn, force=False, started_file=None):
    """Đọc các dòng JSONL hợp lệ để resume kèm kiểm tra dấu vân tay phiên bản + phần cứng `host_id` + SHA-256 đầu vào.
    Cấm trộn khác máy chủ khi resume để bảo toàn so sánh ghép cặp cùng CPU (H4).
    Chỉ tự cắt-sửa nguyên tử khi có đúng 1 dòng cuối chưa kết thúc `\\n` bị cắt dở (do dừng đột ngột)."""
    if force:
        for p in (out_file, manifest_file, started_file):
            if p is not None and p.exists():
                p.unlink()
        return set(), {}

    if (out_file.exists() or (started_file is not None and started_file.exists())) and not manifest_file.exists():
        # H2: từ chối JSONL/WAL mồ côi thiếu manifest để không mất lịch sử `planned_blocks` và kiểm tra trùng hạt giống
        raise SystemExit(
            f"Từ chối resume {out_file.name}: thiếu tệp manifest {manifest_file.name}. "
            f"Hãy đổi --run-id hoặc dùng --force."
        )
    if out_file.exists() and out_file.stat().st_size > 0 and (started_file is None or not started_file.exists()):
        # H2: từ chối resume khi tệp kết quả có dữ liệu nhưng bị mất toàn bộ nhật ký bắt đầu WAL `.started.jsonl`
        raise SystemExit(
            f"Từ chối resume {out_file.name}: thiếu nhật ký bắt đầu WAL {started_file.name if started_file else '(none)'} "
            f"trong khi tệp kết quả đã có dữ liệu. Hãy đổi --run-id hoặc dùng --force."
        )

    if manifest_file.exists():
        man = json.loads(manifest_file.read_text(encoding="utf-8"))
        for k, expected in (
            ("exp_fingerprint", exp_fp),
            ("suite", suite),
            ("wall_budget_s", float(wall_b)),
            ("workers", int(eff_workers)),
            ("sep", float(sep_v)),
            ("orient", orient),
            ("host_id", host_id),
        ):
            if man.get(k) != expected:
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: manifest {k}={man.get(k)!r} != hiện tại {expected!r}. "
                    f"Hãy đổi --run-id hoặc dùng --force."
                )
        for cname, h_old in man.get("case_hashes", {}).items():
            if cname in case_hashes and h_old != case_hashes[cname]:
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: manifest case {cname} hash={h_old} != {case_hashes[cname]}."
                )

    done = set()
    attempt_counts = {}
    if not out_file.exists():
        return done, attempt_counts
    # Đọc mức byte rồi giải mã từng dòng riêng lẻ; CHỈ tự cắt-sửa khi dòng cuối bị cắt dở KHÔNG có `\n` (L1)
    raw_bytes = out_file.read_bytes()
    has_trailing_nl = raw_bytes.endswith(b"\n")
    needs_rewrite = bool(raw_bytes) and not has_trailing_nl
    raw_lines = raw_bytes.split(b"\n")
    if raw_lines and raw_lines[-1] == b"":
        raw_lines = raw_lines[:-1]
    valid_lines = []
    for idx, raw_line in enumerate(raw_lines):
        if raw_line.endswith(b"\r"):
            raw_line = raw_line[:-1]
        if not raw_line.strip():
            needs_rewrite = True
            continue
        try:
            line = raw_line.decode("utf-8")
            r = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            if idx == len(raw_lines) - 1 and not has_trailing_nl:
                needs_rewrite = True
                continue
            raise SystemExit(f"Từ chối resume {out_file.name}: bản ghi hỏng hoàn chỉnh tại dòng {idx + 1}: {e}")
        if not isinstance(r, dict):
            raise SystemExit(f"Từ chối resume {out_file.name}: dòng {idx + 1} không phải JSON object.")
        rec_fp = r.get("exp_fingerprint")
        if rec_fp != exp_fp:
            raise SystemExit(
                f"Từ chối resume {out_file.name}: bản ghi dòng {idx + 1} có exp_fingerprint={rec_fp} "
                f"!= hiện tại {exp_fp}. Hãy đổi --run-id hoặc dùng --force."
            )
        try:
            cname = r["case"]
            rec_sha = r["input_sha256"]
            rec_status = r["status"]
            if not isinstance(rec_status, str) or not rec_status.strip() or "converted_strict" not in r:
                raise ValueError("thiếu trường kết quả bắt buộc (status/converted_strict)")
            if cname in case_hashes and rec_sha != case_hashes[cname]:
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: ca {cname} có input_sha256={rec_sha} "
                    f"!= hiện tại {case_hashes[cname]}."
                )
            # Cấm trộn cấu hình hoặc khác máy chủ kể cả khi thiếu file manifest (H4/M3)
            if (
                r["suite"] != suite
                or float(r["wall_budget_s"]) != float(wall_b)
                or int(r["workers"]) != int(eff_workers)
                or float(r["sep"]) != float(sep_v)
                or r.get("orient") != orient
                or r.get("host_id") != host_id
            ):
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: dòng {idx + 1} lệch cấu hình/máy chủ "
                    f"(suite={r['suite']}, wall={r['wall_budget_s']}, workers={r['workers']}, sep={r['sep']}, orient={r.get('orient')}, host={r.get('host_id')}) "
                    f"!= hiện tại ({suite}, {wall_b}, {eff_workers}, {sep_v}, {orient}, {host_id})."
                )
            # M3: xác thực `native_seed` lưu trong lịch sử khớp đúng `_native_case_seed()` và đưa vào chữ ký resume
            expected_ns = _native_case_seed(cname, r["n_target"], r["seed"])
            rec_ns = int(r["native_seed"])
            if rec_ns != expected_ns:
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: dòng {idx + 1} có native_seed={rec_ns} != {expected_ns}."
                )
            sig = sig_fn(
                cname, r["n_target"], r["seed"], rec_ns, r["suite"], r["arm"],
                r["wall_budget_s"], r["workers"], r["sep"], r["orient"], r["opts_json"],
                rec_fp, rec_sha,
            )
        except (KeyError, TypeError, ValueError) as e:
            raise SystemExit(f"Từ chối resume {out_file.name}: bản ghi dòng {idx + 1} sai lược đồ ({e}).")
        attempt_counts[sig] = attempt_counts.get(sig, 0) + 1
        # M1/L1: chỉ cho phép chạy lại các lỗi hạ tầng thoáng qua (`is_retryable_infra`), tối đa `MAX_INFRA_ATTEMPTS` tổng lượt
        rec_retryable = bool(r.get("is_retryable_infra")) if "is_retryable_infra" in r else (r.get("status") in INFRA_RETRY_STATUSES)
        if (not rec_retryable) or attempt_counts[sig] >= MAX_INFRA_ATTEMPTS:
            done.add(sig)
        valid_lines.append(line)
    if needs_rewrite:
        tmp = out_file.with_name(f"{out_file.name}.tmp{os.getpid()}")
        tmp.write_text("".join(l + "\n" for l in valid_lines), encoding="utf-8")
        os.replace(tmp, out_file)
    return done, attempt_counts


def _shuffle_seed(fname, n_target, seed):
    h = hashlib.sha256(f"E21|{fname}|{int(n_target)}|{int(seed)}".encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


def _native_case_seed(fname, n_target, seed):
    """L1: hạt giống 32-bit riêng cho từng cặp (case, n_target, seed) để tránh dùng chung luồng ngẫu nhiên
    giữa các ca khác nhau nhưng giữ tuyệt đối giống nhau giữa mọi nhánh ghép cặp trong cùng 1 khối."""
    h = hashlib.sha256(f"E21SEED|{fname}|{int(n_target)}|{int(seed)}".encode("utf-8")).digest()
    return int.from_bytes(h[:4], "big")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suite", choices=sorted(SUITES), required=True)
    ap.add_argument("--case-set", choices=sorted(CASE_SETS), default="screen12")
    ap.add_argument("--slice", default="0:12")
    ap.add_argument("--seeds", default="100,200")
    ap.add_argument("--wall", type=float, default=65.0)
    ap.add_argument("--workers", type=int, default=None, help="Mặc định None -> dùng đúng _default_sp_workers() như production")
    ap.add_argument("--sep", type=float, default=float(solver.DEFAULT_CFG["sp_sep"]))
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--data-dir", default=str(DATA))
    ap.add_argument("--force", action="store_true", help="Xóa dữ liệu cũ của run-id để chạy lại từ đầu")
    a = ap.parse_args()

    i0, i1 = (int(x) for x in a.slice.split(":"))
    cases = CASE_SETS[a.case_set][i0:i1]
    seeds = list(dict.fromkeys(int(x) for x in a.seeds.split(",") if x.strip()))
    # L1: từ chối ngay lịch chạy rỗng hoặc tham số ngân sách/tham số không hợp lệ trước khi tạo manifest
    if not cases or not seeds:
        raise SystemExit(f"Lịch chạy rỗng: slice={a.slice!r} ({len(cases)} ca), seeds={a.seeds!r} ({len(seeds)} seed).")
    if not math.isfinite(a.wall) or a.wall <= 0.0:
        raise SystemExit(f"Ngân sách --wall không hợp lệ: {a.wall!r} (phải là số hữu hạn > 0).")
    if not math.isfinite(a.sep) or a.sep < 0.0:
        raise SystemExit(f"Tham số --sep không hợp lệ: {a.sep!r} (phải là số hữu hạn >= 0).")
    if a.workers is not None and a.workers < 1:
        raise SystemExit(f"Tham số --workers không hợp lệ: {a.workers!r} (phải >= 1).")
    arms = SUITES[a.suite]
    data_dir = Path(a.data_dir)
    eff_workers = solver._default_sp_workers(a.workers)
    eff_orient = str(solver.CFG_OVERRIDE.get("sp_orient", solver.DEFAULT_CFG["sp_orient"]))
    exp_fp, fp_detail = compute_exp_fingerprint()
    case_hashes = {fname: _file_sha256(data_dir / fname) for fname, _ in cases}

    out_dir = NEST / "exp_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{a.run_id}.jsonl"
    started_file = out_dir / f"{a.run_id}.started.jsonl"
    manifest_file = out_dir / f"{a.run_id}.manifest.json"
    if a.force and started_file.exists():
        started_file.unlink()

    def _sig(case, n_t, seed, nseed, suite, arm, wall_b, workers, sep_v, orient_v, opts_j, fp, inp_sha):
        return (case, int(n_t), int(seed), int(nseed), suite, arm, float(wall_b), int(workers), float(sep_v), orient_v, opts_j, fp, inp_sha)

    session_id = uuid.uuid4().hex[:12]
    host_id = _compute_host_id()
    done, attempt_counts = _load_and_repair_resume(
        out_file, manifest_file, exp_fp, a.suite, a.wall, eff_workers, a.sep, eff_orient, host_id, case_hashes, _sig,
        force=a.force, started_file=started_file,
    )
    # H2 (vòng 32): xác thực nghiêm ngặt nhật ký bắt đầu WAL (`<run_id>.started.jsonl`) TRƯỚC khi lập lịch!
    # Nếu WAL bị rách/hỏng/lệch suite-fingerprint -> từ chối resume fail-closed ngay (không bao giờ ghi nối lên dòng rách
    # hay bỏ qua bản ghi hỏng để tránh chạy lại có chọn lọc). Lưu đầy đủ provenance gốc (`started_last_meta`) cho L1.
    started_counts_prior = {}
    started_last_meta = {}
    if started_file.exists():
        raw_wal = started_file.read_bytes()
        wal_has_nl = raw_wal.endswith(b"\n")
        wal_lines = raw_wal.split(b"\n")
        if wal_lines and wal_lines[-1] == b"":
            wal_lines = wal_lines[:-1]
        clean_wal_lines = []
        for w_idx, raw_wl in enumerate(wal_lines):
            if raw_wl.endswith(b"\r"):
                raw_wl = raw_wl[:-1]
            if not raw_wl.strip():
                continue
            try:
                wl_str = raw_wl.decode("utf-8")
                rs = json.loads(wl_str)
            except (UnicodeDecodeError, json.JSONDecodeError) as we:
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: nhật ký bắt đầu WAL {started_file.name} bị rách/hỏng tại dòng {w_idx + 1} ({we}). "
                    f"Hãy kiểm tra tệp WAL hoặc chạy phiên mới với --run-id khác / --force."
                )
            if not isinstance(rs, dict) or rs.get("suite") not in (None, a.suite) or rs.get("exp_fingerprint") not in (None, exp_fp):
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: nhật ký WAL {started_file.name} dòng {w_idx + 1} lệch suite/fingerprint."
                )
            try:
                k_s = (rs["case"], int(rs["n_target"]), int(rs["seed"]), rs["arm"])
            except (KeyError, TypeError, ValueError) as ke:
                raise SystemExit(
                    f"Từ chối resume {out_file.name}: nhật ký WAL {started_file.name} dòng {w_idx + 1} thiếu khóa bắt buộc ({ke})."
                )
            started_counts_prior[k_s] = started_counts_prior.get(k_s, 0) + 1
            started_last_meta[k_s] = rs
            clean_wal_lines.append(wl_str)
        if raw_wal and not wal_has_nl:
            # Mọi dòng đều hợp lệ JSON nhưng thiếu ký tự xuống dòng cuối -> vá nguyên tử `\n` trước khi nối tiếp
            tmp_w = started_file.with_name(f"{started_file.name}.tmp{os.getpid()}")
            with open(tmp_w, "w", encoding="utf-8") as wf:
                wf.write("".join(l + "\n" for l in clean_wal_lines))
                wf.flush()
                os.fsync(wf.fileno())
            os.replace(tmp_w, started_file)
    completed_counts_prior = {}
    if out_file.exists():
        for ln_c in out_file.read_text(encoding="utf-8").splitlines():
            if not ln_c.strip():
                continue
            rc_j = json.loads(ln_c)
            k_c = (rc_j["case"], int(rc_j["n_target"]), int(rc_j["seed"]), rc_j["arm"])
            completed_counts_prior[k_c] = completed_counts_prior.get(k_c, 0) + 1
    interrupted_prior_keys = {
        k for k, cnt in started_counts_prior.items()
        if cnt > completed_counts_prior.get(k, 0)
    }
    planned_blocks = [[fname, int(n_t), int(s)] for fname, n_t in cases for s in seeds]
    if (out_file.exists() or started_file.exists()) and not manifest_file.exists():
        # H2: từ chối JSONL/WAL mồ côi thiếu manifest để không mất lịch sử `planned_blocks` và kiểm tra trùng hạt giống
        raise SystemExit(
            f"Từ chối resume {out_file.name}: thiếu tệp manifest {manifest_file.name}. "
            f"Hãy đổi --run-id hoặc dùng --force."
        )

    if manifest_file.exists():
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        prev_blocks = manifest.get("planned_blocks", [])
        merged_blocks = sorted({tuple(b) for b in prev_blocks} | {tuple(b) for b in planned_blocks})
        manifest["planned_blocks"] = [list(b) for b in merged_blocks]
        merged_hashes = dict(manifest.get("case_hashes", {}))
        merged_hashes.update(case_hashes)
        manifest["case_hashes"] = merged_hashes
    else:
        manifest = {
            "run_id": a.run_id,
            "suite": a.suite,
            "planned_blocks": planned_blocks,
            "wall_budget_s": a.wall,
            "workers": eff_workers,
            "workers_requested": a.workers,
            "sep": a.sep,
            "orient": eff_orient,
            "host_id": host_id,
            "exp_fingerprint": exp_fp,
            "fingerprint_detail": fp_detail,
            "case_hashes": case_hashes,
        }
    # M1: kiểm chứng tính duy nhất của hạt giống native 32-bit trên TOÀN BỘ hợp khối (cũ + mới)
    seen_nseeds = {}
    for fname_, nt_, s_ in manifest["planned_blocks"]:
        ns_ = _native_case_seed(fname_, nt_, s_)
        if ns_ in seen_nseeds and seen_nseeds[ns_] != (fname_, int(nt_), int(s_)):
            raise SystemExit(f"Đụng độ native_seed {ns_} giữa {seen_nseeds[ns_]} và {(fname_, nt_, s_)}")
        seen_nseeds[ns_] = (fname_, int(nt_), int(s_))
    # H3: vô hiệu hóa trạng thái `reconciliation.complete` cũ TRƯỚC khi bắt đầu chạy/mở rộng phiên
    manifest["reconciliation"] = {"complete": False, "status": "in_progress"}
    tmp_m = manifest_file.with_name(f"{manifest_file.name}.tmp{os.getpid()}")
    tmp_m.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_m, manifest_file)

    arm_opts_map = {an: aopts for an, _ra, aopts in arms}
    exec_seq = 0
    ctx = mp.get_context("spawn")
    for fname, n_target in cases:
        inp_sha = case_hashes[fname]
        inp = validator.load_json_strict((data_dir / fname).read_text(encoding="utf-8"))
        # M4: KHÔNG gọi đồng bộ `validator.validate_input(inp)` không có hạn cứng trong tiến trình harness;
        # tiến trình con `_BoundedValidator` tự kiểm tra đầu vào một cách cô lập có hạn cứng khi `ensure_ready()`.
        spec = None
        # H1 + M3: đảm bảo validator con đã sẵn sàng (`ensure_ready`) TRƯỚC khi tính hạn `prep_timeout_s` cho TỪNG
        # cấu hình điều trị để tuyệt đối không dồn phí khởi động lạnh (spawn/import/validate_input) lên nhóm baseline!
        case_ckpt_key = os.urandom(32).hex()
        bv = sparrow_engine._BoundedValidator(ctx, inp, ckpt_key=case_ckpt_key)
        prepped_by_key = {}
        has_polygon = any("vertices" in p for p in inp["pieces"])
        prep_timeout_s = min(15.0, max(5.0, float(a.wall)))
        try:
            def _prepare_key_for_arm(pkey_):
                """H1 + M1: chỉ cache kết quả tiền xử lý THÀNH CÔNG (hình học tất định); TUYỆT ĐỐI KHÔNG cache lỗi
                tiền xử lý chéo sang các nhánh/hạt giống khác để 1 lần timeout thoáng qua không nhân bản thành nhiều thất bại!
                Trả `(ready_ok, prepped_or_None, prep_err_or_None)`."""
                if pkey_ in prepped_by_key:
                    return True, prepped_by_key[pkey_], None
                if not bv.ensure_ready(timeout=15.0):
                    bv.close(join_deadline=time.monotonic(), force_kill=True)
                    return False, None, None
                p_st, _ub_p, oversized_p, prepped_p, _ube_p, p_err = bv.prep(
                    eff_orient, a.sep, pkey_[0], pkey_[1], False, time.monotonic() + prep_timeout_s,
                )
                if p_st == "ok" and (not oversized_p) and prepped_p is not None:
                    prepped_by_key[pkey_] = prepped_p
                    return True, prepped_p, None
                return True, None, f"prep_{p_st}:{p_err or ('oversized' if oversized_p else 'empty')}"

            def _compute_sym_stats():
                # M2: tách riêng mảnh xoay tự do liên tục (`angs is None`) khỏi tập góc rời rạc để không đếm nhầm `None` là 0 góc
                base_wr_ = bool(BASE_OPTS["wall_reclaim"])
                p_ns = prepped_by_key.get((base_wr_, False))
                p_s = prepped_by_key.get((base_wr_, True))
                if p_ns is not None and p_s is not None:
                    removed_ = sum(
                        max(0, len(a_ns[5]) - len(a_s[5]))
                        for a_ns, a_s in zip(p_ns, p_s)
                        if a_ns[5] is not None and a_s[5] is not None
                    )
                    unrestricted_ = sum(1 for a_ns in p_ns if a_ns[5] is None)
                    return removed_, unrestricted_
                return None, None

            # H2 (vòng 35): KHÔNG chạy vòng warm-up tiền xử lý trước phân bổ ngẫu nhiên (tránh tạo các lần thử lại ẩn
            # bất đối xứng theo số nhánh dùng chung khóa); mỗi cấu hình chỉ gọi `bv.prep()` đúng trong nhánh đã ghi WAL!
            sym_angles_removed, sym_unrestricted_pieces = None, None
            for seed in seeds:
                order = list(arms)
                rng = random.Random(_shuffle_seed(fname, n_target, seed))
                rng.shuffle(order)
                # L2: đánh dấu `block_resumed` từ CẢ bản ghi hoàn tất LẪN nhật ký bắt đầu `started_counts_prior`
                # (bắt được cả trường hợp phiên trước chết ngay ở nhánh đầu tiên chưa kịp ghi kết quả).
                nseed = _native_case_seed(fname, n_target, seed)
                block_sigs = [
                    _sig(fname, n_target, seed, nseed, a.suite, an_, a.wall, eff_workers, a.sep, eff_orient, json.dumps(op_, sort_keys=True), exp_fp, inp_sha)
                    for an_, _ra_, op_ in order
                ]
                block_had_prior_session = any(
                    attempt_counts.get(s, 0) > 0
                    or started_counts_prior.get((fname, int(n_target), int(seed), an_), 0) > 0
                    for (an_, _ra_, _op_), s in zip(order, block_sigs)
                )
                for arm_order_pos, (arm_name, ref_arm, opts) in enumerate(order):
                    opts_j = json.dumps(opts, sort_keys=True)
                    sig = _sig(fname, n_target, seed, nseed, a.suite, arm_name, a.wall, eff_workers, a.sep, eff_orient, opts_j, exp_fp, inp_sha)
                    arm_k = (fname, int(n_target), int(seed), arm_name)
                    # H2 + L1: nếu nhánh đã có lượt bắt đầu bền vững bị cắt ngang ở phiên trước -> hiện thực hóa ngay bản ghi
                    # kết cục ITT `INTERRUPTED_UNFINISHED` với đúng provenance gốc (attempt_id, session_id, exec_seq, start_epoch_s)
                    # từ WAL và đánh dấu `done`, TUYỆT ĐỐI KHÔNG rerun!
                    if sig not in done and arm_k in interrupted_prior_keys:
                        orig_rs = started_last_meta.get(arm_k, {})
                        next_attempt_seq = int(orig_rs.get("attempt_seq") or (attempt_counts.get(sig, 0) + 1))
                        rec = {
                            "arm": arm_name,
                            "ref_arm": ref_arm,
                            "seed": seed,
                            "native_seed": int(nseed),
                            "n_target": n_target,
                            "orient": eff_orient,
                            "wall_budget_s": a.wall,
                            "workers": eff_workers,
                            "workers_requested": a.workers,
                            "sep": a.sep,
                            "opts_json": opts_j,
                            "attempt_id": orig_rs.get("attempt_id"),
                            "arm_start_epoch_s": orig_rs.get("start_epoch_s"),
                            "recovered_epoch_s": round(time.time(), 3),
                            "recovered_in_session_id": session_id,
                            "wall_actual_s": None,
                            "decision_wall_s": None,
                            "teardown_s": None,
                            "status": "INTERRUPTED_UNFINISHED",
                            "error_class": "host_interruption",
                            "had_validator_error": False,
                            "is_infra_error": True,
                            "is_engine_failure": False,
                            "is_retryable_infra": False,
                            "post_accept_ipc_err": False,
                            "post_outcome_ipc_err": False,
                            "pre_treatment_ipc_err": False,
                            "post_treatment_ipc_err": False,
                            "is_valid_experimental_obs": True,
                            "treatment_effective": None,
                            "treatment_config_applied": False,
                            "treatment_factor": None,
                            "expl_mode": "native_total_time",
                            "expl_frac_effective": None,
                            "sym_dedup_potential_removed": int(sym_angles_removed) if sym_angles_removed is not None else None,
                            "sym_dedup_applied_removed": None,
                            "sym_unrestricted_pieces": int(sym_unrestricted_pieces) if sym_unrestricted_pieces is not None else None,
                            "n_discrete_angles_total": None,
                            "n_unrestricted_pieces": None,
                            "has_polygon": bool(has_polygon),
                            "treatment_phase_started": False,
                            "native_entry_intent_confirmed": False,
                            "native_activity_confirmed": False,
                            "native_entry_state": "interrupted",
                            "native_started": False,
                            "parent_terminated": False,
                            "spontaneous_exit": False,
                            "proven_feasible": False,
                            "ckpt_recovered_feasible": False,
                            "ckpt_recovery_io_err": False,
                            "saw_unevaluated_feas": False,
                            "geom_feasibility_unknown": True,
                            "conversion_outcome_unambiguous": False,
                            "validator_ready": False,
                            "converted_strict": False,
                            "converted_late": False,
                            "val_timeout_unknown": False,
                            "t_convert_s": None,
                            "t_convert_raw_s": None,
                            "val_s": None,
                            "val_total_s": 0.0,
                            "min_real_w": None,
                            "min_real_w_raw": None,
                            "min_real_w_all_raw": None,
                            "native_min_w_raw": None,
                            "n_w_suppressed": 0,
                            "min_real_w_exact": False,
                            "min_real_w_censored": True,
                            "full_wall_observed": False,
                            "pipe_drained": False,
                            "drain_truncated": False,
                            "pipe_clean_eof": False,
                            "pipe_saw_ipc_err": False,
                            "pipe_teardown_truncation": False,
                            "miss_outcome": "censored:interrupted_unfinished",
                            "censor_reason": "interrupted_unfinished",
                            "w_accepted": None,
                            "configured_secs": None,
                            "rem_at_child_enter_raw": None,
                            "rem_before_pad_raw": None,
                            "expl_secs": None,
                            "cmpr_secs": None,
                            "child_entered": None,
                            "instance_ready": None,
                            "solve_entry_intent_t": None,
                            "solve_entered": None,
                            "native_solve_entered_confirmed": False,
                            "feas_observed_t": None,
                            "feas_emitted_t": None,
                            "emit_prep_s": None,
                            "feas_received_raw_s": None,
                            "last_feas_emitted_t": None,
                            "last_feas_received_raw_s": None,
                            "time_to_last_feas_s": None,
                            "child_spawn_s": None,
                            "spawn_overhead_s": None,
                            "native_solve_s": None,
                            "native_exposure_s": None,
                            "unconfirmed_intent_elapsed_s": None,
                            "native_exposure_child_s": None,
                            "post_solve_emit_s": None,
                            "native_exposure_to_feas_s": None,
                            "ipc_transfer_s": None,
                            "native_completed": False,
                            "saw_final_event": False,
                            "returned_sol_emitted": False,
                            "first_expl_feas": None,
                            "first_cmpr_feas": None,
                            "solve_returned": None,
                            "child_reaped": None,
                            "exit_code": None,
                            "kill_reason": "prior_session_interrupted",
                            "n_feas_events": 0,
                            "n_invalid_rejected": 0,
                            "n_validator_errors": 0,
                            "err": "interrupted_before_persistence",
                            "attempt_seq": next_attempt_seq,
                            "had_prior_interruption": True,
                            "arm_order_pos": arm_order_pos,
                            "exec_seq": orig_rs.get("exec_seq"),
                            "block_resumed": True,
                            "run_id": a.run_id,
                            "session_id": orig_rs.get("session_id") or session_id,
                            "host_id": host_id,
                            "case": fname,
                            "suite": a.suite,
                            "exp_fingerprint": exp_fp,
                            "input_sha256": inp_sha,
                        }
                        with open(out_file, "a", encoding="utf-8") as f:
                            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            f.flush()
                            os.fsync(f.fileno())
                        attempt_counts[sig] = next_attempt_seq
                        done.add(sig)
                        print(
                            f"{fname} n={n_target} s={seed} {arm_name:15s} (try {next_attempt_seq}) -> "
                            f"st=INTERRUPTED_UNFINISHED (không tự chạy lại để chống thiên lệch sống sót)",
                            flush=True,
                        )
                        continue
                    # H3: chỉ tự thử lại tại chỗ đối với `VALIDATOR_NOT_READY` thuần tiền-điều-trị (tối đa MAX_INFRA_ATTEMPTS tổng lượt)
                    while sig not in done:
                        exec_seq += 1
                        next_attempt_seq = attempt_counts.get(sig, 0) + 1
                        attempt_id = uuid.uuid4().hex[:16]
                        # H2 + L1: ghi nhật ký bắt đầu bền vững (flush + fsync BẮT BUỘC kèm `attempt_id` & `exec_seq`) TRƯỚC khi chạy nhánh
                        with open(started_file, "a", encoding="utf-8") as sf:
                            sf.write(json.dumps({
                                "attempt_id": attempt_id, "exec_seq": exec_seq,
                                "case": fname, "n_target": int(n_target), "seed": int(seed), "native_seed": int(nseed),
                                "suite": a.suite, "arm": arm_name, "attempt_seq": next_attempt_seq,
                                "session_id": session_id, "exp_fingerprint": exp_fp,
                                "start_epoch_s": round(time.time(), 3),
                            }, ensure_ascii=False) + "\n")
                            sf.flush()
                            os.fsync(sf.fileno())
                        pkey = (bool(opts.get("wall_reclaim", True)), bool(opts.get("sym_dedup", False)))
                        # H1 + M1: mỗi nhánh tự lấy cache hình học thành công hoặc tự chạy `bv.prep()` độc lập TRƯỚC `t0`
                        prep_ready_ok, arm_prepped, arm_prep_err = _prepare_key_for_arm(pkey)
                        if sym_angles_removed is None:
                            sym_angles_removed, sym_unrestricted_pieces = _compute_sym_stats()
                        rec = run_one_arm(
                            ctx, inp, spec, n_target, arm_name, ref_arm, opts, seed, nseed, a.wall, eff_workers, a.workers,
                            a.sep, eff_orient, val_client=bv, prepped=arm_prepped,
                            sym_angles_removed=sym_angles_removed, sym_unrestricted_pieces=sym_unrestricted_pieces,
                            has_polygon=has_polygon, ref_opts=arm_opts_map.get(ref_arm), ckpt_key=case_ckpt_key,
                            prep_err=arm_prep_err, force_validator_not_ready=(not prep_ready_ok),
                        )
                        attempt_counts[sig] = next_attempt_seq
                        rec["attempt_id"] = attempt_id
                        rec["attempt_seq"] = next_attempt_seq
                        rec["had_prior_interruption"] = bool(arm_k in interrupted_prior_keys)
                        rec["arm_order_pos"] = arm_order_pos
                        rec["exec_seq"] = exec_seq
                        rec["block_resumed"] = block_had_prior_session
                        rec["run_id"] = a.run_id
                        rec["session_id"] = session_id
                        rec["host_id"] = host_id
                        rec["case"] = fname
                        rec["suite"] = a.suite
                        rec["exp_fingerprint"] = exp_fp
                        rec["input_sha256"] = inp_sha
                        with open(out_file, "a", encoding="utf-8") as f:
                            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            f.flush()
                            os.fsync(f.fileno())
                        if (not rec["is_retryable_infra"]) or attempt_counts[sig] >= MAX_INFRA_ATTEMPTS:
                            done.add(sig)
                        print(
                            f"{fname} n={n_target} s={seed} {arm_name:15s} (try {rec['attempt_seq']}) -> "
                            f"st={rec['status']:14s} conv={int(rec['converted_strict'])} "
                            f"w={rec['min_real_w']} t_conv={rec['t_convert_s']} "
                            f"cfg={rec['configured_secs']}s exp={rec['native_exposure_s']}s wall={rec['wall_actual_s']}s "
                            f"rc={rec['exit_code']} kill={rec['kill_reason']}",
                            flush=True,
                        )
        finally:
            bv.close()

    # H1 (vòng 34): đối chiếu 2 chiều theo `attempt_id` -> trọn bộ danh tính thí nghiệm
    # `(case, n_target, seed, arm, attempt_seq, session_id)` để không thể tráo ID giữa 2 nhánh/2 lượt!
    arm_meta_map = {an: (ra, json.dumps(op, sort_keys=True)) for an, ra, op in arms}
    latest_by_sig = {}
    valid_seen_keys = set()
    completed_total_by_key = {}
    out_by_aid = {}
    out_missing_aid = 0
    out_dup_aid = 0
    dup_valid_rows = 0
    mismatched_rows = 0
    if out_file.exists():
        for ln in out_file.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            r = json.loads(ln)
            an_r = r.get("arm")
            exp_meta = arm_meta_map.get(an_r)
            if (
                exp_meta is None
                or r.get("ref_arm") != exp_meta[0]
                or r.get("opts_json") != exp_meta[1]
                or r.get("exp_fingerprint") != exp_fp
                or r.get("suite") != a.suite
            ):
                mismatched_rows += 1
                continue
            s_key = (r["case"], int(r["n_target"]), int(r["seed"]), an_r)
            completed_total_by_key[s_key] = completed_total_by_key.get(s_key, 0) + 1
            aid_r = r.get("attempt_id")
            if not aid_r:
                out_missing_aid += 1
            elif aid_r in out_by_aid:
                out_dup_aid += 1
            else:
                out_by_aid[aid_r] = (
                    r["case"], int(r["n_target"]), int(r["seed"]), an_r,
                    int(r.get("attempt_seq") or 0), r.get("session_id"),
                )
            if r.get("is_valid_experimental_obs"):
                if s_key in valid_seen_keys:
                    dup_valid_rows += 1
                valid_seen_keys.add(s_key)
            latest_by_sig[s_key] = r
    started_total_by_key = {}
    wal_by_aid = {}
    wal_missing_aid = 0
    wal_dup_aid = 0
    corrupt_start_lines = 0
    if started_file.exists():
        for ln_s in started_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            if not ln_s.strip():
                continue
            try:
                rs = json.loads(ln_s)
                if rs.get("suite") not in (None, a.suite) or rs.get("exp_fingerprint") not in (None, exp_fp):
                    mismatched_rows += 1
                    continue
                ks = (rs["case"], int(rs["n_target"]), int(rs["seed"]), rs["arm"])
                started_total_by_key[ks] = started_total_by_key.get(ks, 0) + 1
                aid_s = rs.get("attempt_id")
                if not aid_s:
                    wal_missing_aid += 1
                elif aid_s in wal_by_aid:
                    wal_dup_aid += 1
                else:
                    wal_by_aid[aid_s] = (
                        rs["case"], int(rs["n_target"]), int(rs["seed"]), rs["arm"],
                        int(rs.get("attempt_seq") or 0), rs.get("session_id"),
                    )
            except Exception:
                corrupt_start_lines += 1
                continue
    wal_attempt_ids = set(wal_by_aid.keys())
    out_attempt_ids = set(out_by_aid.keys())
    aid_identity_mismatches = sum(
        1 for aid_ in (wal_attempt_ids & out_attempt_ids)
        if wal_by_aid[aid_] != out_by_aid[aid_]
    )
    unmatched_wal_starts = len(wal_attempt_ids - out_attempt_ids) + wal_missing_aid + wal_dup_aid + corrupt_start_lines
    unmatched_completed_rows = len(out_attempt_ids - wal_attempt_ids) + out_missing_aid + out_dup_aid
    interrupted_starts = max(
        unmatched_wal_starts,
        corrupt_start_lines + sum(
            max(0, cnt - completed_total_by_key.get(ks, 0))
            for ks, cnt in started_total_by_key.items()
        ),
    )
    all_blocks = manifest.get("planned_blocks", planned_blocks)
    arm_names = [an for an, _ra, _op in arms]
    planned_key_set = {(fn_, int(nt_), int(sd_), an_) for fn_, nt_, sd_ in all_blocks for an_ in arm_names}
    unexpected_out_keys = len(set(completed_total_by_key.keys()) - planned_key_set)
    unexpected_wal_keys = len(set(started_total_by_key.keys()) - planned_key_set)
    planned_runs = len(all_blocks) * len(arm_names)
    valid_runs = 0
    clean_exec_runs = 0
    interrupted_arm_obs = 0
    exhausted_infra = 0
    missing_runs = 0
    complete_blocks = 0
    CLEAN_STATUSES = {
        sparrow_engine.STATUS_ACCEPTED,
        sparrow_engine.STATUS_COMPLETED_MISS,
        sparrow_engine.STATUS_DEADLINE,
        sparrow_engine.STATUS_INVALID,
    }
    for fn_, nt_, sd_ in all_blocks:
        blk_ok = True
        for an_ in arm_names:
            r = latest_by_sig.get((fn_, int(nt_), int(sd_), an_))
            if r is None:
                missing_runs += 1
                blk_ok = False
            elif r.get("is_valid_experimental_obs"):
                valid_runs += 1
                if r.get("status") == "INTERRUPTED_UNFINISHED" or r.get("had_prior_interruption"):
                    interrupted_arm_obs += 1
                    blk_ok = False
                # M3: chỉ tính `clean_exec_obs` khi chạy vào native, kết cục chuyển đổi hoàn toàn rõ ràng,
                # không có bất định validator/hình học, ống IPC đã xả hoàn tất và không có lỗi IPC/cắt cụt teardown.
                elif (
                    r.get("status") in CLEAN_STATUSES
                    and r.get("native_activity_confirmed")
                    and not r.get("is_infra_error")
                    and not r.get("is_engine_failure")
                    and not r.get("had_validator_error")
                    and not r.get("val_timeout_unknown")
                    and not r.get("geom_feasibility_unknown")
                    and bool(r.get("conversion_outcome_unambiguous"))
                    and bool(r.get("pipe_drained"))
                    and not r.get("drain_truncated")
                    and not r.get("pipe_saw_ipc_err")
                    and not r.get("post_accept_ipc_err")
                    and not r.get("post_outcome_ipc_err")
                    and (r.get("status") == sparrow_engine.STATUS_ACCEPTED or not r.get("pipe_teardown_truncation"))
                    and (r.get("status") != sparrow_engine.STATUS_DEADLINE or bool(r.get("pipe_clean_eof")))
                ):
                    clean_exec_runs += 1
            else:
                exhausted_infra += 1
                blk_ok = False
        if blk_ok:
            complete_blocks += 1
    primary_ok = bool(
        missing_runs == 0
        and exhausted_infra == 0
        and mismatched_rows == 0
        and aid_identity_mismatches == 0
        and unexpected_out_keys == 0
        and unexpected_wal_keys == 0
        and dup_valid_rows == 0
        and interrupted_starts == 0
        and unmatched_completed_rows == 0
        and interrupted_arm_obs == 0
    )
    manifest["reconciliation"] = {
        "planned_arm_runs": planned_runs,
        "valid_experimental_obs": valid_runs,
        "clean_exec_obs": clean_exec_runs,
        "interrupted_arm_obs": interrupted_arm_obs,
        "exhausted_infra_runs": exhausted_infra,
        "missing_arm_runs": missing_runs,
        "mismatched_suite_rows": mismatched_rows,
        "attempt_id_identity_mismatches": aid_identity_mismatches,
        "unexpected_out_keys": unexpected_out_keys,
        "unexpected_wal_keys": unexpected_wal_keys,
        "duplicate_valid_rows": dup_valid_rows,
        "interrupted_unfinished_starts": interrupted_starts,
        "unmatched_completed_rows": unmatched_completed_rows,
        "complete_paired_blocks": complete_blocks,
        "total_planned_blocks": len(all_blocks),
        "complete": primary_ok,
        "primary_itt_certified": primary_ok,
        "uninterrupted_complete": primary_ok,
    }
    tmp_m2 = manifest_file.with_name(f"{manifest_file.name}.tmp{os.getpid()}")
    tmp_m2.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_m2, manifest_file)
    print(
        f"[RECONCILE] planned={planned_runs} valid={valid_runs} clean={clean_exec_runs} "
        f"interrupted_obs={interrupted_arm_obs} interrupted_starts={interrupted_starts} "
        f"unmatched_out={unmatched_completed_rows} unexpected_out={unexpected_out_keys} "
        f"unexpected_wal={unexpected_wal_keys} exhausted_infra={exhausted_infra} "
        f"missing={missing_runs} mismatched={mismatched_rows} dup_valid={dup_valid_rows} "
        f"complete_blocks={complete_blocks}/{len(all_blocks)}",
        flush=True,
    )
    if not primary_ok:
        sys.exit(2)


if __name__ == "__main__":
    main()
