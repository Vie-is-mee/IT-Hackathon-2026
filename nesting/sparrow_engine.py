"""Engine sparrow (E15–E18): knapsack (số bộ tối đa trên tấm L x W) quy về chuỗi bài toán quyết định strip packing,
mỗi bài giải bằng sparrow (Gardeyn, Vanden Berghe, Wauters 2025, arXiv 2509.13329; MIT) qua gói Python spyrrow (MIT),
lõi va chạm jagua-rs (MPL-2.0, dùng nguyên dạng).

Thiết kế leo thang an toàn (bracketed escalation):
  - Khởi đầu thăm dò n_start = start_frac * UB với ngân sách giới hạn (không đốt hết giờ nếu mật độ tối đa < start_frac);
    nếu không đạt, lùi dần theo ước lượng wmin (hoặc chia đôi) cho tới khi tìm được nghiệm hợp lệ đầu tiên lo >= 1.
  - Bước nhảy thích nghi n_jump = floor(lo * L / w) được giới hạn thời gian thăm dò khi n_jump > lo + 1;
    nếu nhảy quá đà (overshoot), thu hẹp khung (lo, jump_ceiling) về trung điểm/ước lượng cho tới sát biên lo + 1,
    không bao giờ mất các giá trị n trung gian.
  - Ở đúng biên lo + 1: cấp toàn bộ ngân sách còn lại; tùy chọn lộ trình 2 pha (coarse-to-exact / warm-start mrr4 -> free).
  - Kiểm biên an toàn: hình tròn ngoại tiếp 64 cạnh (nếu r sát W/2 khiến đa giác ngoại tiếp > W thì nhường đường C1 ngay
    trong 1 ms); mảnh đa giác không lọt ở mọi góc mrr4 tự động mở sang xoay tự do; build_output dịch cứng vi sai biên
    f32 rồi luôn kiểm bằng validator.check (strict) trước khi nhận.
"""
import math
import multiprocessing as mp
import queue
import threading
import time

import validator

FEAS = {"ExplFeas", "CmprFeas", "Final"}
MAX_ITEMS = 3000  # dữ liệu train: tối đa 1.428 mảnh ở cận trên; vượt trần => để solver dùng đường cũ
CIRCLE_SIDES = 64


def item_shape(p, k=CIRCLE_SIDES):
    if p.get("circle") or "radius" in p:
        r = float(p["radius"]) / math.cos(math.pi / k) + 1e-6  # đa giác đều ngoại tiếp
        return [(r * math.cos(2 * math.pi * i / k), r * math.sin(2 * math.pi * i / k)) for i in range(k)], True
    vs = [tuple(map(float, v)) for v in p["vertices"]]
    # Đưa đa giác về tâm (0, 0) bằng float64 trước khi nạp vào jagua-rs (f32):
    # tránh mất chính xác f32 (~0,125 mm) nếu đầu vào có tọa độ gốc lệch ±1e6 mm.
    # Phép xoay+dời trên hình đã tịnh tiến về tâm vẫn là phép biến đổi cứng chính xác của đa giác gốc.
    cx = sum(x for x, _ in vs) / len(vs)
    cy = sum(y for _, y in vs) / len(vs)
    return [(x - cx, y - cy) for x, y in vs], False


def mrr_angle(verts):
    """Góc (độ, trong [0, 90)) đưa hộp bao xoay nhỏ nhất của mảnh về song song trục."""
    from shapely.geometry import Polygon
    cx = sum(v[0] for v in verts) / len(verts)
    cy = sum(v[1] for v in verts) / len(verts)
    c = list(Polygon([(v[0] - cx, v[1] - cy) for v in verts]).minimum_rotated_rectangle.exterior.coords)
    if len(c) < 2:
        return 0.0
    (x0, y0), (x1, y1) = c[0], c[1]
    if abs(x1 - x0) + abs(y1 - y0) < 1e-12:
        return 0.0
    return round(-math.degrees(math.atan2(y1 - y0, x1 - x0)) % 90.0, 6)


def _angle_fits(verts, deg, L, W):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    xs = [c * x - s * y for x, y in verts]
    ys = [s * x + c * y for x, y in verts]
    return (max(xs) - min(xs) <= L + 1e-6) and (max(ys) - min(ys) <= W + 1e-6)


def orientations(p, mode, L=None, W=None):
    """E16/E18: tập góc cho sparrow. free = xoay tự do (None); ortho4 = 4 góc vuông; mrr4 = 4 góc vuông quanh góc hộp bao
    nhỏ nhất (trùng ortho4 với mảnh đã nằm theo trục); mix8 = ortho4 ∪ mrr4. Tròn: không cần xoay.
    Nếu truyền L, W mà không có góc nào trong tập góc rời rạc đặt vừa tấm L x W => tự mở sang xoay tự do (None)."""
    if mode == "free":
        return None
    if p.get("circle") or "radius" in p:
        return [0.0]
    o4 = {0.0, 90.0, 180.0, 270.0}
    if mode == "ortho4":
        angs = sorted(o4)
    else:
        t = mrr_angle(p["vertices"])
        m = {round((t + 90 * k) % 360, 6) for k in range(4)}
        angs = sorted(m | o4) if mode == "mix8" else sorted(m)
    if L is not None and W is not None:
        verts = [tuple(map(float, v)) for v in p["vertices"]]
        if not any(_angle_fits(verts, deg, L, W) for deg in angs):
            return None
    return angs


def _has_oversized_circle(inp):
    """Kiểm tra nhanh nếu có hình tròn lớn tới mức đa giác ngoại tiếp 64 cạnh vượt khổ W (vd r=750 trên W=1500)."""
    L, W = float(inp["L"]), float(inp["W"])
    for p in inp["pieces"]:
        if p.get("circle") or "radius" in p:
            diam_circ = 2.0 * (float(p["radius"]) / math.cos(math.pi / CIRCLE_SIDES) + 1e-6)
            if diam_circ > W - 1e-4 or diam_circ > L - 1e-4:
                return True
    return False


def _make_inst(inp, n, orient):
    import spyrrow
    L, W = float(inp["L"]), float(inp["W"])
    items = [
        spyrrow.Item(
            p["id"],
            item_shape(p)[0],
            demand=n * int(p["quantity"]),
            allowed_orientations=orientations(p, orient, L=L, W=W),
        )
        for p in inp["pieces"]
    ]
    return spyrrow.StripPackingInstance("x", strip_height=W, items=items)


def _run_with_pump(inst, cfg, n, L, q, init_sol=None):
    import spyrrow
    pq = spyrrow.ProgressQueue()
    done = threading.Event()
    state = {"sent_feas": False}

    def pump():
        wbest = float("inf")
        wfeas = float("inf")
        last_feas_t = 0.0
        while not done.is_set():
            for rt, sol in pq.drain():
                name = repr(rt).split(".")[-1]
                if not any(name.endswith(f) for f in FEAS):
                    continue
                if sol.width <= L:
                    now = time.time()
                    # Không thoát pump() ngay sau lần feas đầu: nếu cha loại do sai số biên hiếm, lần sau vẫn được gửi.
                    if sol.width < wfeas - 1e-4 or now - last_feas_t >= 0.5:
                        wfeas = min(wfeas, sol.width)
                        last_feas_t = now
                        state["sent_feas"] = True
                        q.put(("feas", n, sol.width, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
                elif sol.width < wbest - 0.5:
                    wbest = sol.width
                    q.put(("prog", n, sol.width, None))
            time.sleep(0.05)

    th = threading.Thread(target=pump, daemon=True)
    th.start()
    try:
        sol = inst.solve(cfg, progress=pq, initial_solution=init_sol)
    finally:
        done.set()
        th.join(1)
    if sol.width <= L:
        q.put(("feas", n, sol.width, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
    else:
        q.put(("prog", n, sol.width, None))
    return sol


def _child(inp, n, secs, workers, sep, seed, q, orient="mrr4", opts=None):
    import spyrrow
    opts = opts or {}
    L = float(inp["L"])
    t0 = time.time()
    conc = opts.get("conc")
    poly_simpl = opts.get("poly_simpl", 0.001)
    ws_free = bool(opts.get("ws_free", False)) and orient != "free" and secs >= 12.0
    ws_frac = float(opts.get("ws_frac", 0.65))
    ws_exact = bool(opts.get("ws_exact", False))
    ws_et = bool(opts.get("ws_et", False))

    cfg_extra = {}
    if conc is not None:
        cfg_extra["narrow_concavity_cutoff"] = tuple(conc)
    if poly_simpl != 0.001:
        cfg_extra["poly_simpl_tolerance"] = poly_simpl

    try:
        inst1 = _make_inst(inp, n, orient)
        if not ws_free:
            cfg1 = spyrrow.StripPackingConfig(
                early_termination=False,
                total_computation_time=max(1, int(secs)),
                num_workers=workers,
                seed=seed,
                min_items_separation=sep,
                **cfg_extra,
            )
            sol = _run_with_pump(inst1, cfg1, n, L, q)
            q.put(("end", n, sol.width, None))
            return

        # Lộ trình 2 pha trên bước biên: Pha 1 (orient, vd mrr4) -> Pha 2 warm-start sang free (xoay tự do liên tục)
        t1 = max(2, int(round(secs * ws_frac)))
        sep1 = float(opts.get("ws_sep1", sep))
        cfg1 = spyrrow.StripPackingConfig(
            early_termination=ws_et,
            total_computation_time=t1,
            num_workers=workers,
            seed=seed,
            min_items_separation=sep1,
            **cfg_extra,
        )
        sol1 = _run_with_pump(inst1, cfg1, n, L, q)
        if sol1.width <= L:
            q.put(("end", n, sol1.width, None))
            return

        rem2 = int(round(secs - (time.time() - t0)))
        if rem2 < 2:
            q.put(("end", n, sol1.width, None))
            return

        e2 = max(1, int(round(rem2 * float(opts.get("ws_e2_frac", 0.2)))))
        c2 = max(1, rem2 - e2)
        inst2 = _make_inst(inp, n, "free")

        sol2 = None
        if ws_exact:
            sep2 = float(opts.get("ws_sep2", max(1.003, round(sep1 - 0.002, 4))))
            try:
                cfg2 = spyrrow.StripPackingConfig(
                    early_termination=False, total_computation_time=None,
                    exploration_time=e2, compression_time=c2,
                    num_workers=workers, seed=seed + 100,
                    min_items_separation=sep2,
                    poly_simpl_tolerance=None, narrow_concavity_cutoff=None,
                )
                sol2 = _run_with_pump(inst2, cfg2, n, L, q, init_sol=sol1)
            except ValueError:
                sol2 = None
        else:
            try:
                cfg2 = spyrrow.StripPackingConfig(
                    early_termination=False, total_computation_time=None,
                    exploration_time=e2, compression_time=c2,
                    num_workers=workers, seed=seed + 100,
                    min_items_separation=sep1, **cfg_extra,
                )
                sol2 = _run_with_pump(inst2, cfg2, n, L, q, init_sol=sol1)
            except ValueError:
                sep2 = float(opts.get("ws_sep2", max(1.003, round(sep1 - 0.002, 4))))
                try:
                    cfg2 = spyrrow.StripPackingConfig(
                        early_termination=False, total_computation_time=None,
                        exploration_time=e2, compression_time=c2,
                        num_workers=workers, seed=seed + 100,
                        min_items_separation=sep2,
                        poly_simpl_tolerance=None, narrow_concavity_cutoff=None,
                    )
                    sol2 = _run_with_pump(inst2, cfg2, n, L, q, init_sol=sol1)
                except ValueError:
                    sol2 = None

        if sol2 is None:
            # Hiếm gặp: warm-start không tương thích -> chạy mới với thời gian còn lại
            rem3 = max(1, int(round(secs - (time.time() - t0))))
            cfg3 = spyrrow.StripPackingConfig(
                early_termination=False, total_computation_time=rem3,
                num_workers=workers, seed=seed + 200,
                min_items_separation=sep, **cfg_extra,
            )
            sol2 = _run_with_pump(inst2, cfg3, n, L, q)

        q.put(("end", n, min(sol1.width, sol2.width), None))
    except Exception as e:
        try:
            q.put(("err", n, f"{type(e).__name__}: {e}", None))
        except Exception:
            pass


def build_output(inp, placed):
    """Chuyển nghiệm sparrow sang định dạng JSON đề thi. Dịch cứng vi sai biên (< 1 mm) nếu độ rộng tổng nằm gọn trong
    L x W để triệt sai số f32 sát mép 0 / L / W mà không làm đổi bất kỳ khoảng cách hay phép xoay cứng nào."""
    L, W = float(inp["L"]), float(inp["W"])
    meta = {p["id"]: (item_shape(p), p) for p in inp["pieces"]}
    q = {p["id"]: int(p["quantity"]) for p in inp["pieces"]}
    cnt, out = {}, []
    min_x, max_x = float("inf"), float("-inf")
    min_y, max_y = float("inf"), float("-inf")

    for pid, rot, (tx, ty) in placed:
        (shp, circ), p = meta[pid]
        k = cnt.get(pid, 0)
        cnt[pid] = k + 1
        if circ:
            r = float(p["radius"])
            min_x, max_x = min(min_x, tx - r), max(max_x, tx + r)
            min_y, max_y = min(min_y, ty - r), max(max_y, ty + r)
            d = {"piece_id": pid, "center": [float(tx), float(ty)]}
        else:
            a = math.radians(rot)
            c, s = math.cos(a), math.sin(a)
            vs = [[c * x - s * y + tx, s * x + c * y + ty] for x, y in shp]
            for vx, vy in vs:
                if vx < min_x:
                    min_x = vx
                if vx > max_x:
                    max_x = vx
                if vy < min_y:
                    min_y = vy
                if vy > max_y:
                    max_y = vy
            d = {"piece_id": pid, "vertices": vs}
        out.append(dict(d, set_id=k // q[pid] + 1))

    if out:
        dx = dy = 0.0
        span_x, span_y = max_x - min_x, max_y - min_y
        if span_x <= L + 1.5e-6:
            if min_x < 0.0 and -min_x < 1.0:
                dx = -min_x if span_x <= L else (L - span_x) / 2.0 - min_x
            elif max_x > L and (max_x - L) < 1.0:
                dx = L - max_x if span_x <= L else (L - span_x) / 2.0 - min_x
        if span_y <= W + 1.5e-6:
            if min_y < 0.0 and -min_y < 1.0:
                dy = -min_y if span_y <= W else (W - span_y) / 2.0 - min_y
            elif max_y > W and (max_y - W) < 1.0:
                dy = W - max_y if span_y <= W else (W - span_y) / 2.0 - min_y
        if dx != 0.0 or dy != 0.0:
            for d in out:
                if "center" in d:
                    d["center"] = [d["center"][0] + dx, d["center"][1] + dy]
                else:
                    d["vertices"] = [[x + dx, y + dy] for x, y in d["vertices"]]
    return {"placements": out}


def _try_n(ctx, inp, spec, n, step_deadline, t0, workers, sep, seed, orient, opts, trace, wmin):
    """Chạy 1 tiến trình con sparrow cho đúng số bộ n tới step_deadline.
    Trả (status, out_or_None, w_ok_or_None, err_msg_or_None); status ∈ {'ok', 'fail', 'err'}."""
    secs = step_deadline - time.time()
    if secs < 0.5:
        return "fail", None, None, None
    q = ctx.Queue()
    pr = ctx.Process(
        target=_child,
        args=(inp, n, secs, workers, sep, seed, q, orient, opts),
        daemon=True,
    )
    pr.start()
    status, best_out, best_w, err_msg = "fail", None, None, None
    try:
        while time.time() < step_deadline:
            try:
                kind, nn, w_or_msg, placed = q.get(timeout=min(0.5, max(0.01, step_deadline - time.time())))
            except queue.Empty:
                if not pr.is_alive():
                    break
                continue
            if kind == "prog":
                wmin[n] = (round(w_or_msg, 1), round(time.time() - t0, 1))
                continue
            if kind == "err":
                err_msg = str(w_or_msg)
                trace.append((n, round(time.time() - t0, 1), None, f"err:{err_msg[:80]}"))
                status = "err"
                break
            if kind == "feas":
                out = build_output(inp, placed)
                rep = validator.check(inp, out, spec)
                trace.append((n, round(time.time() - t0, 1), round(w_or_msg, 1), rep["n_strict"]))
                if rep["n_strict"] == n:
                    status, best_out, best_w = "ok", out, w_or_msg
                    break
            else:
                trace.append((n, round(time.time() - t0, 1), round(w_or_msg, 1), "end"))
                break
    finally:
        if pr.is_alive():
            pr.kill()
        pr.join(2)
    return status, best_out, best_w, err_msg


def ladder(inp, budget, start_frac=0.5, workers=4, sep=1.02, seed=0, log=None, orient="mrr4", opts=None):
    t0 = time.time()
    deadline = t0 + budget
    spec = validator.validate_input(inp)
    ub = validator.upper_bound(spec)
    L = float(inp["L"])
    per_set = sum(int(p["quantity"]) for p in inp["pieces"])
    max_n = min(ub, MAX_ITEMS // max(1, per_set))
    trace, wmin = [], {}
    opts = dict(opts or {})

    if ub <= 0:
        if log is not None:
            log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), skipped="ub=0")
        return None
    if max(1, int(start_frac * ub)) * per_set > MAX_ITEMS or max_n < 1:
        if log is not None:
            log.update(ub=ub, skipped=f"{max(1, int(start_frac * ub)) * per_set} mảnh > {MAX_ITEMS}")
        return None
    if _has_oversized_circle(inp):
        if log is not None:
            log.update(ub=ub, skipped="oversized_circle_for_64gon")
        return None

    ctx = mp.get_context("spawn")
    lo = 0
    best = None
    last_w = None
    eff_orient = orient
    attempt_id = 0

    # --- Pha A: tìm nghiệm hợp lệ đầu tiên lo >= 1 (không đốt sạch ngân sách nếu start_frac bất khả thi) ---
    n = max(1, min(max_n, int(start_frac * ub)))
    probe_ceiling = None  # nếu n_start thất bại ở probe ngắn, ghi nhớ để không nhảy ngược lên ngay
    probe_wmin = None

    while lo == 0 and time.time() < deadline - 2.0:
        rem = deadline - time.time()
        # Nếu n > 1 chỉ cấp probe ngắn (~15% ngân sách, tối thiểu 8s); nếu n == 1 cấp tới 40% (chừa phần lớn cho C1 nếu fail)
        cap = min(rem, max(8.0, 0.15 * rem)) if n > 1 else min(rem, max(12.0, 0.40 * rem))
        # Chỉ bật warm-start ở bước biên, không cần ở bước thăm dò khởi đầu
        probe_opts = dict(opts, ws_free=False)
        attempt_id += 1
        st, out, w_ok, err = _try_n(
            ctx, inp, spec, n, time.time() + cap, t0, workers, sep, seed + 100 * attempt_id + n,
            eff_orient, probe_opts, trace, wmin,
        )
        if st == "ok":
            lo, best, last_w = n, out, w_ok
            break
        if st == "err":
            if eff_orient != "free":
                eff_orient = "free"
                continue
            # Kể cả xoay tự do cũng không dựng được nghiệm => nhường ngay thời gian còn lại cho C1
            if log is not None:
                log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), err=err)
            return None
        # Probe thất bại (không kịp đạt <= L trong cap): lùi xuống
        probe_ceiling = n if probe_ceiling is None else min(probe_ceiling, n)
        if n in wmin:
            probe_wmin = wmin[n][0]
        if n == 1:
            # Ngay cả 1 bộ cũng không đạt sau cap -> nhường thời gian còn lại cho C1
            if log is not None:
                log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), wmin_fail=wmin.get(1))
            return None
        if n in wmin and wmin[n][0] > L:
            n_down = max(1, min(n - 1, int(n * L / wmin[n][0] * 0.90)))
        else:
            n_down = max(1, n // 2)
        n = n_down

    if lo == 0:
        if log is not None:
            log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), wmin_fail=wmin.get(n))
        return None

    # --- Pha B: leo thang có chặn overshoot + tìm kiếm tối đa tại đúng biên lo + 1 ---
    jump_ceiling = probe_ceiling if (probe_ceiling is not None and probe_ceiling > lo) else None
    ceil_wmin = probe_wmin if jump_ceiling is not None else None
    consec_overshoots = 0
    last_failed_n = None

    while lo + 1 <= max_n and time.time() < deadline - 2.0:
        rem = deadline - time.time()
        if jump_ceiling is not None and jump_ceiling > lo + 1:
            if consec_overshoots <= 1 and ceil_wmin is not None and ceil_wmin > L:
                n_try = int(jump_ceiling * L / ceil_wmin * 0.96)
                n_try = max(lo + 1, min(jump_ceiling - 1, n_try))
            else:
                n_try = (lo + jump_ceiling) // 2
        elif jump_ceiling is None and last_w is not None:
            n_try = min(max_n, max(lo + 1, int(lo * L / max(last_w, 1e-9))))
        else:
            n_try = lo + 1

        is_frontier = (n_try == lo + 1)
        if is_frontier:
            step_dl = deadline
            step_opts = opts
        else:
            # Nhảy vượt nhiều bậc: giới hạn thời gian thăm dò để nếu overshoot vẫn còn đủ giờ thu hẹp về biên thật
            cap = min(rem, max(10.0, 0.25 * rem))
            step_dl = time.time() + cap
            step_opts = dict(opts, ws_free=False)

        attempt_id += 1
        st, out, w_ok, err = _try_n(
            ctx, inp, spec, n_try, step_dl, t0, workers, sep, seed + 100 * attempt_id + n_try,
            eff_orient, step_opts, trace, wmin,
        )
        if st == "ok":
            lo, best, last_w = n_try, out, w_ok
            consec_overshoots = 0
            if jump_ceiling is not None and lo >= jump_ceiling:
                jump_ceiling, ceil_wmin = None, None
            continue
        if st == "err":
            if eff_orient != "free":
                eff_orient = "free"
                continue
            last_failed_n = n_try
            break
        if is_frontier:
            last_failed_n = n_try
            break
        # Overshoot ở bước nhảy > lo + 1: hạ trần xuống n_try để bước sau thu hẹp vào (lo, n_try)
        jump_ceiling = n_try
        ceil_wmin = wmin[n_try][0] if n_try in wmin else None
        consec_overshoots += 1
        last_w = None

    if log is not None:
        log.update(
            ub=ub,
            trace=trace,
            t=round(time.time() - t0, 1),
            wmin_fail=wmin.get(last_failed_n) if last_failed_n is not None else None,
            orient_used=eff_orient,
        )
    return best
