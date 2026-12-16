"""Engine sparrow (E15–E19): knapsack (số bộ tối đa trên tấm L x W) quy về chuỗi bài toán quyết định strip packing,
mỗi bài giải bằng sparrow (Gardeyn, Vanden Berghe, Wauters 2025, arXiv 2509.13329; MIT) qua gói Python spyrrow (MIT),
lõi va chạm jagua-rs (MPL-2.0, dùng nguyên dạng).

Đóng góp thuật toán của đội trên lõi sparrow:
  1. Thu hồi đệm mép vải (wall-padding reclamation): jagua-rs nới khoảng cách `sep` cả với 4 mép biên (gây lãng phí
     2*sep theo cả W và L dù đề cho phép mảnh chạm mép vải). Ta chạy strip cao H_eff = W + 2*sep - 0,004 mm, kiểm độ
     rộng thật real_span <= L x W rồi tịnh tiến cứng toàn bộ bố cục vào [0, L] x [0, W] và kiểm strict validator.
  2. Chọn góc MRR4 có kiểm tra tính lọt biên (mảnh chỉ lọt góc chéo tự mở sang xoay tự do); căn tâm đa giác ở float64
     trước khi nạp vào jagua-rs (f32) để chống mất chính xác khi tọa độ gốc lệch ±1e6 mm.
  3. Leo thang có khung (bracketed escalation): thăm dò n_start có giới hạn thời gian + lùi tự động khi mật độ thấp;
     chặn overshoot khi bước nhảy > lo + 1 bằng thu hẹp khung / nhị phân O(log); cấp trọn ngân sách ở đúng biên lo + 1.
  4. Kiểm biên an toàn: hình tròn ngoại tiếp 64 cạnh (nếu vượt khổ W thì nhường ngay cho C1); mọi lời giải đều qua
     validator.check (strict) trước khi nhận.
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
    nhỏ nhất; mix8 = ortho4 ∪ mrr4. Nếu không có góc nào trong tập rời rạc đặt vừa tấm L x W => tự mở sang xoay tự do."""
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


def _has_oversized_circle(inp, sep=1.02, wall_reclaim=True):
    """Kiểm tra nhanh nếu có hình tròn lớn tới mức đa giác ngoại tiếp 64 cạnh vượt chiều cao hữu ích trong jagua-rs."""
    L, W = float(inp["L"]), float(inp["W"])
    usable_w = (W - 0.004) if wall_reclaim else (W - 2.0 * sep - 0.004)
    usable_l = (L - 0.004) if wall_reclaim else (L - 2.0 * sep - 0.004)
    for p in inp["pieces"]:
        if p.get("circle") or "radius" in p:
            diam_circ = 2.0 * (float(p["radius"]) / math.cos(math.pi / CIRCLE_SIDES) + 1e-6)
            if diam_circ > usable_w or diam_circ > usable_l:
                return True
    return False


def _effective_strip_height(W, sep, wall_reclaim):
    """jagua-rs tự chừa `sep` ở cả mép dưới và mép trên => cấp W + 2*sep - 0,004 để mảnh thật dùng trọn khổ W."""
    if wall_reclaim and sep > 0.004:
        return W + 2.0 * sep - 0.004
    return W


def _make_inst(inp, n, orient, sep=1.02, wall_reclaim=True):
    import spyrrow
    L, W = float(inp["L"]), float(inp["W"])
    H_eff = _effective_strip_height(W, sep, wall_reclaim)
    usable_w = W - 0.004 if wall_reclaim else W - 2.0 * sep
    items = [
        spyrrow.Item(
            p["id"],
            item_shape(p)[0],
            demand=n * int(p["quantity"]),
            allowed_orientations=orientations(p, orient, L=L, W=usable_w),
        )
        for p in inp["pieces"]
    ]
    return spyrrow.StripPackingInstance("x", strip_height=H_eff, items=items)


def _real_span(placed_items, meta_local):
    """Tính nhanh (span_x, span_y) thực tế của đa giác/hình tròn gốc (loại bỏ đệm 2*sep của jagua-rs)."""
    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    for pi in placed_items:
        shp, circ, r = meta_local[pi.id]
        tx, ty = pi.translation
        if circ:
            if tx - r < min_x: min_x = tx - r
            if tx + r > max_x: max_x = tx + r
            if ty - r < min_y: min_y = ty - r
            if ty + r > max_y: max_y = ty + r
        else:
            a = math.radians(pi.rotation)
            c, s = math.cos(a), math.sin(a)
            for x, y in shp:
                vx = c * x - s * y + tx
                vy = s * x + c * y + ty
                if vx < min_x: min_x = vx
                if vx > max_x: max_x = vx
                if vy < min_y: min_y = vy
                if vy > max_y: max_y = vy
    return max_x - min_x, max_y - min_y


def _make_cfg(secs, workers, sep, seed, cfg_extra, expl_frac=None, early_termination=False):
    import spyrrow
    secs_i = max(1, int(secs))
    if expl_frac is not None and secs_i >= 2:
        e = max(1, min(secs_i - 1, int(round(secs_i * expl_frac))))
        c = max(1, secs_i - e)
        return spyrrow.StripPackingConfig(
            early_termination=early_termination,
            total_computation_time=None,
            exploration_time=e,
            compression_time=c,
            num_workers=workers,
            seed=seed,
            min_items_separation=sep,
            **cfg_extra,
        )
    return spyrrow.StripPackingConfig(
        early_termination=early_termination,
        total_computation_time=secs_i,
        num_workers=workers,
        seed=seed,
        min_items_separation=sep,
        **cfg_extra,
    )


def _run_with_pump(inst, cfg, n, L, W, sep, wall_reclaim, meta_local, q, init_sol=None):
    import spyrrow
    pq = spyrrow.ProgressQueue()
    done = threading.Event()
    check_thresh = L + (2.0 * sep + 4.0 if wall_reclaim else 0.0)

    def _eval_and_emit(sol, wbest, wfeas, last_feas_t):
        if wall_reclaim:
            if sol.width <= check_thresh:
                sx, sy = _real_span(sol.placed_items, meta_local)
                if sx <= L + 1e-6 and sy <= W + 1e-6:
                    now = time.time()
                    if sx < wfeas - 1e-4 or now - last_feas_t >= 0.5:
                        wfeas = min(wfeas, sx)
                        last_feas_t = now
                        q.put(("feas", n, sx, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
                    return wbest, wfeas, last_feas_t, True
                if sx < wbest - 0.5:
                    wbest = sx
                    q.put(("prog", n, sx, None))
                return wbest, wfeas, last_feas_t, False
            est_w = max(0.0, sol.width - 2.0 * sep)
            if est_w < wbest - 0.5:
                wbest = est_w
                q.put(("prog", n, est_w, None))
            return wbest, wfeas, last_feas_t, False
        # Đường không wall_reclaim (để đối chứng A/B chuẩn E17)
        if sol.width <= L:
            now = time.time()
            if sol.width < wfeas - 1e-4 or now - last_feas_t >= 0.5:
                wfeas = min(wfeas, sol.width)
                last_feas_t = now
                q.put(("feas", n, sol.width, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
            return wbest, wfeas, last_feas_t, True
        if sol.width < wbest - 0.5:
            wbest = sol.width
            q.put(("prog", n, sol.width, None))
        return wbest, wfeas, last_feas_t, False

    def pump():
        wbest = float("inf")
        wfeas = float("inf")
        last_feas_t = 0.0
        while not done.is_set():
            for rt, sol in pq.drain():
                name = repr(rt).split(".")[-1]
                if not any(name.endswith(f) for f in FEAS):
                    continue
                wbest, wfeas, last_feas_t, _ = _eval_and_emit(sol, wbest, wfeas, last_feas_t)
            time.sleep(0.05)

    th = threading.Thread(target=pump, daemon=True)
    th.start()
    try:
        sol = inst.solve(cfg, progress=pq, initial_solution=init_sol)
    finally:
        done.set()
        th.join(1)
    # Phát kết quả cuối (luôn kiểm span thật khi bật wall_reclaim)
    if wall_reclaim:
        sx, sy = _real_span(sol.placed_items, meta_local)
        if sx <= L + 1e-6 and sy <= W + 1e-6:
            q.put(("feas", n, sx, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
        else:
            q.put(("prog", n, sx, None))
        return sol, sx
    if sol.width <= L:
        q.put(("feas", n, sol.width, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
    else:
        q.put(("prog", n, sol.width, None))
    return sol, sol.width


def _child(inp, n, secs, workers, sep, seed, q, orient="mrr4", opts=None):
    import spyrrow
    opts = opts or {}
    L, W = float(inp["L"]), float(inp["W"])
    t0 = time.time()
    wall_reclaim = bool(opts.get("wall_reclaim", True))
    conc = opts.get("conc")
    poly_simpl = opts.get("poly_simpl", 0.001)
    expl_frac = opts.get("expl_frac")
    iter_lim = opts.get("iter_no_imprv_limit")
    strike_lim = opts.get("strike_limit")
    ws_free = bool(opts.get("ws_free", False)) and orient != "free" and secs >= 12.0
    ws_frac = float(opts.get("ws_frac", 0.65))
    ws_exact = bool(opts.get("ws_exact", False))
    ws_et = bool(opts.get("ws_et", False))

    cfg_extra = {}
    if conc is not None:
        cfg_extra["narrow_concavity_cutoff"] = tuple(conc)
    if poly_simpl != 0.001:
        cfg_extra["poly_simpl_tolerance"] = poly_simpl
    if iter_lim is not None:
        cfg_extra["iter_no_imprv_limit"] = int(iter_lim)
    if strike_lim is not None:
        cfg_extra["strike_limit"] = int(strike_lim)

    meta_local = {
        p["id"]: (*item_shape(p), float(p.get("radius") or 0.0))
        for p in inp["pieces"]
    }

    try:
        inst1 = _make_inst(inp, n, orient, sep=sep, wall_reclaim=wall_reclaim)
        if not ws_free:
            cfg1 = _make_cfg(secs, workers, sep, seed, cfg_extra, expl_frac=expl_frac, early_termination=False)
            _, eff_w = _run_with_pump(inst1, cfg1, n, L, W, sep, wall_reclaim, meta_local, q)
            q.put(("end", n, eff_w, None))
            return

        # Lộ trình 2 pha tùy chọn (tắt theo mặc định sau kết quả E18b/E18c)
        t1 = max(2, int(round(secs * ws_frac)))
        sep1 = float(opts.get("ws_sep1", sep))
        inst1 = _make_inst(inp, n, orient, sep=sep1, wall_reclaim=wall_reclaim)
        cfg1 = _make_cfg(t1, workers, sep1, seed, cfg_extra, expl_frac=expl_frac, early_termination=ws_et)
        sol1, eff_w1 = _run_with_pump(inst1, cfg1, n, L, W, sep1, wall_reclaim, meta_local, q)
        if eff_w1 <= L:
            q.put(("end", n, eff_w1, None))
            return

        rem2 = int(round(secs - (time.time() - t0)))
        if rem2 < 2:
            q.put(("end", n, eff_w1, None))
            return

        e2_frac = float(opts.get("ws_e2_frac", 0.2))
        sep2 = float(opts.get("ws_sep2", max(1.003, round(sep1 - 0.002, 4))))
        inst2 = _make_inst(inp, n, "free", sep=sep2 if ws_exact else sep1, wall_reclaim=wall_reclaim)
        eff_w2 = eff_w1
        try:
            extra2 = dict(poly_simpl_tolerance=None, narrow_concavity_cutoff=None) if ws_exact else cfg_extra
            cfg2 = _make_cfg(rem2, workers, sep2 if ws_exact else sep1, seed + 100, extra2, expl_frac=e2_frac)
            _, eff_w2 = _run_with_pump(inst2, cfg2, n, L, W, sep2 if ws_exact else sep1, wall_reclaim, meta_local, q, init_sol=sol1)
        except ValueError:
            rem3 = max(1, int(round(secs - (time.time() - t0))))
            inst2b = _make_inst(inp, n, "free", sep=sep2, wall_reclaim=wall_reclaim)
            try:
                cfg2b = _make_cfg(rem3, workers, sep2, seed + 100,
                                  dict(poly_simpl_tolerance=None, narrow_concavity_cutoff=None), expl_frac=e2_frac)
                _, eff_w2 = _run_with_pump(inst2b, cfg2b, n, L, W, sep2, wall_reclaim, meta_local, q, init_sol=sol1)
            except ValueError:
                pass
        q.put(("end", n, min(eff_w1, eff_w2), None))
    except Exception as e:
        try:
            q.put(("err", n, f"{type(e).__name__}: {e}", None))
        except Exception:
            pass


def build_output(inp, placed, anchor_origin=False):
    """Chuyển nghiệm sparrow sang định dạng JSON đề thi.
    - anchor_origin=True (khi bật wall_reclaim): tịnh tiến cứng toàn bộ bố cục để sát gốc (0, 0) (chừa biên vi sai
      0,0005 mm khi còn dư >= 0,001 mm, hoặc căn giữa nếu sát khít L/W) — bảo toàn 100% khoảng cách và phép xoay cứng.
    - anchor_origin=False: chỉ dịch vi sai biên f32 (< 1 mm) nếu lấn nhẹ ra ngoài [0, L] x [0, W]."""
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
                if vx < min_x: min_x = vx
                if vx > max_x: max_x = vx
                if vy < min_y: min_y = vy
                if vy > max_y: max_y = vy
            d = {"piece_id": pid, "vertices": vs}
        out.append(dict(d, set_id=k // q[pid] + 1))

    if out:
        dx = dy = 0.0
        span_x, span_y = max_x - min_x, max_y - min_y
        if anchor_origin:
            if span_x <= L + 1.5e-6:
                margin_x = 0.0005 if span_x <= L - 0.001 else (L - span_x) / 2.0
                dx = margin_x - min_x
            if span_y <= W + 1.5e-6:
                margin_y = 0.0005 if span_y <= W - 0.001 else (W - span_y) / 2.0
                dy = margin_y - min_y
        else:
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
    wall_reclaim = bool((opts or {}).get("wall_reclaim", True))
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
                out = build_output(inp, placed, anchor_origin=wall_reclaim)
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
    import spyrrow  # noqa: F401 — fail sớm trong 1 ms nếu thiếu thư viện để nhường trọn ngân sách cho C1
    t0 = time.time()
    deadline = t0 + budget
    spec = validator.validate_input(inp)
    ub = validator.upper_bound(spec)
    L = float(inp["L"])
    per_set = sum(int(p["quantity"]) for p in inp["pieces"])
    max_n = min(ub, MAX_ITEMS // max(1, per_set))
    trace, wmin = [], {}
    opts = dict(opts or {})
    wall_reclaim = bool(opts.get("wall_reclaim", True))

    if ub <= 0:
        if log is not None:
            log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), skipped="ub=0")
        return None
    if max(1, int(start_frac * ub)) * per_set > MAX_ITEMS or max_n < 1:
        if log is not None:
            log.update(ub=ub, skipped=f"{max(1, int(start_frac * ub)) * per_set} mảnh > {MAX_ITEMS}")
        return None
    if _has_oversized_circle(inp, sep=sep, wall_reclaim=wall_reclaim):
        if log is not None:
            log.update(ub=ub, skipped="oversized_circle_for_64gon")
        return None

    ctx = mp.get_context("spawn")
    lo = 0
    best = None
    last_w = None
    eff_orient = orient
    attempt_id = 0

    # --- Pha A: tìm nghiệm hợp lệ đầu tiên lo >= 1 ---
    n = max(1, min(max_n, int(start_frac * ub)))
    probe_ceiling = None
    probe_wmin = None

    while lo == 0 and time.time() < deadline - 2.0:
        rem = deadline - time.time()
        cap = min(rem, max(8.0, 0.15 * rem)) if n > 1 else min(rem, max(12.0, 0.40 * rem))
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
            if log is not None:
                log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), err=err)
            return None
        probe_ceiling = n if probe_ceiling is None else min(probe_ceiling, n)
        if n in wmin:
            probe_wmin = wmin[n][0]
        if n == 1:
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
