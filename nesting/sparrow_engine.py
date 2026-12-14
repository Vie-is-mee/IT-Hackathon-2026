"""Engine sparrow (E15): knapsack (số bộ tối đa trên tấm L x W) quy về chuỗi bài toán quyết định strip packing,
mỗi bài giải bằng sparrow (Gardeyn, Vanden Berghe, Wauters 2025, arXiv 2509.13329; MIT) qua gói Python spyrrow (MIT),
lõi va chạm jagua-rs (MPL-2.0, dùng nguyên dạng).

Leo thang n từ start_frac * cận trên: tiến trình con giải strip packing (cao W, demand = n * quantity) và gửi về ngay
lời giải KHẢ THI đầu tiên có chiều dài <= L (báo cáo ExplFeas / CmprFeas / Final; các báo cáo còn chồng lấn bị bỏ).
Tiến trình cha kiểm bằng validator.check (strict) rồi dừng con, chuyển sang n + 1. Hết giờ: trả lời giải hợp lệ tốt nhất.
Hình tròn -> đa giác đều 64 cạnh ngoại tiếp (luôn chứa hình thật => khe thật >= khe sparrow bảo đảm).
"""
import math
import multiprocessing as mp
import queue
import threading
import time

import validator


def item_shape(p, k=64):
    if p.get("circle") or "radius" in p:
        r = p["radius"] / math.cos(math.pi / k) + 1e-6  # ngoại tiếp
        return [(r * math.cos(2 * math.pi * i / k), r * math.sin(2 * math.pi * i / k)) for i in range(k)], True
    return [tuple(map(float, v)) for v in p["vertices"]], False



def mrr_angle(verts):
    """Góc (độ, trong [0, 90)) đưa hộp bao xoay nhỏ nhất của mảnh về song song trục."""
    from shapely.geometry import Polygon
    c = list(Polygon(verts).minimum_rotated_rectangle.exterior.coords)
    (x0, y0), (x1, y1) = c[0], c[1]
    return round(-math.degrees(math.atan2(y1 - y0, x1 - x0)) % 90.0, 6)


def orientations(p, mode):
    """E16: tập góc cho sparrow. free = xoay tự do (None); ortho4 = 4 góc vuông; mrr4 = 4 góc vuông quanh góc hộp bao
    nhỏ nhất (trùng ortho4 với mảnh đã nằm theo trục); mix8 = ortho4 ∪ mrr4. Tròn: không cần xoay."""
    if mode == "free":
        return None
    if "radius" in p:
        return [0.0]
    o4 = {0.0, 90.0, 180.0, 270.0}
    if mode == "ortho4":
        return sorted(o4)
    t = mrr_angle(p["vertices"])
    m = {round((t + 90 * k) % 360, 6) for k in range(4)}
    return sorted(m | o4) if mode == "mix8" else sorted(m)


FEAS = {"ExplFeas", "CmprFeas", "Final"}
MAX_ITEMS = 3000  # dữ liệu train: tối đa 1.428 mảnh ở cận trên; vượt trần => để solver dùng đường cũ


def _child(inp, n, secs, workers, sep, seed, q, orient="mrr4"):
    import spyrrow
    items = [spyrrow.Item(p["id"], item_shape(p)[0], demand=n * int(p["quantity"]),
                          allowed_orientations=orientations(p, orient))
             for p in inp["pieces"]]
    inst = spyrrow.StripPackingInstance("x", strip_height=float(inp["W"]), items=items)
    cfg = spyrrow.StripPackingConfig(early_termination=False, total_computation_time=max(1, int(secs)),
                                     num_workers=workers, seed=seed, min_items_separation=sep)
    pq = spyrrow.ProgressQueue()
    L = float(inp["L"])
    done = threading.Event()

    def pump():
        wbest = float("inf")
        while not done.is_set():
            for rt, sol in pq.drain():
                name = repr(rt).split(".")[-1]
                if not any(name.endswith(f) for f in FEAS):
                    continue
                if sol.width <= L:
                    q.put(("feas", n, sol.width, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
                    return
                if sol.width < wbest - 0.5:  # chẩn đoán: lời giải khả thi ngắn nhất (> L) đến giờ
                    wbest = sol.width
                    q.put(("prog", n, sol.width, None))
            time.sleep(0.05)

    th = threading.Thread(target=pump, daemon=True)
    th.start()
    sol = inst.solve(cfg, progress=pq)
    done.set()
    th.join(1)
    if sol.width <= L:
        q.put(("feas", n, sol.width, [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items]))
    q.put(("end", n, sol.width, None))


def build_output(inp, placed):
    meta = {p["id"]: (item_shape(p), p) for p in inp["pieces"]}
    q = {p["id"]: int(p["quantity"]) for p in inp["pieces"]}
    cnt, out = {}, []
    for pid, rot, (tx, ty) in placed:
        (shp, circ), p = meta[pid]
        k = cnt.get(pid, 0)
        cnt[pid] = k + 1
        if circ:
            d = {"piece_id": pid, "center": [tx, ty]}
        else:
            a = math.radians(rot)
            c, s = math.cos(a), math.sin(a)
            d = {"piece_id": pid, "vertices": [[c * x - s * y + tx, s * x + c * y + ty] for x, y in shp]}
        out.append(dict(d, set_id=k // q[pid] + 1))
    return {"placements": out}


def ladder(inp, budget, start_frac=0.5, workers=4, sep=1.02, seed=0, log=None, orient="mrr4"):
    t0 = time.time()
    deadline = t0 + budget
    spec = validator.validate_input(inp)
    ub = validator.upper_bound(spec)
    n = max(1, int(start_frac * ub))
    per_set = sum(int(p["quantity"]) for p in inp["pieces"])
    best, trace, wmin = None, [], {}
    if n * per_set > MAX_ITEMS:
        if log is not None:
            log.update(ub=ub, skipped=f"{n * per_set} mảnh > {MAX_ITEMS}")
        return None
    ctx = mp.get_context("spawn")
    while n <= ub and time.time() < deadline - 2:
        q = ctx.Queue()
        pr = ctx.Process(target=_child, args=(inp, n, deadline - time.time(), workers, sep, seed + n, q, orient), daemon=True)
        pr.start()
        ok = False
        while time.time() < deadline:
            try:
                kind, nn, w, placed = q.get(timeout=min(0.5, max(0.01, deadline - time.time())))
            except queue.Empty:
                if not pr.is_alive():
                    break
                continue
            if kind == "prog":
                wmin[n] = (round(w, 1), round(time.time() - t0, 1))
                continue
            if kind == "feas":
                out = build_output(inp, placed)
                rep = validator.check(inp, out, spec)
                trace.append((n, round(time.time() - t0, 1), round(w, 1), rep["n_strict"]))
                if rep["n_strict"] == n:
                    best, ok = out, True
                    break
            else:
                trace.append((n, round(time.time() - t0, 1), round(w, 1), "end"))
                break
        pr.kill()
        pr.join(2)
        if not ok:
            break
        # bước thích nghi: w là chiều dài lời giải khả thi ĐẦU TIÊN (chưa nén) => n * L / w ước lượng thấp sức chứa
        n = min(ub, max(n + 1, int(n * float(inp["L"]) / max(w, 1e-9))))
        if n * per_set > MAX_ITEMS or (best is not None and n <= trace[-1][0]):
            break
    if log is not None:
        log.update(ub=ub, trace=trace, t=round(time.time() - t0, 1), wmin_fail=wmin.get(n))
    return best
