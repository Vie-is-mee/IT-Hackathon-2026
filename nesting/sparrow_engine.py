"""Engine sparrow (E15–C3.1): knapsack (số bộ tối đa trên tấm L x W) quy về chuỗi bài toán quyết định strip packing,
mỗi bài giải bằng sparrow (Gardeyn, Vanden Berghe, Wauters 2025, arXiv 2509.13329; MIT) qua gói Python spyrrow (MIT),
lõi va chạm jagua-rs (MPL-2.0, dùng nguyên dạng).

Đóng góp thuật toán & kiến trúc của đội trên lõi sparrow:
  1. Thu hồi đệm mép vải (wall-padding reclamation): jagua-rs nới khoảng cách `sep` cả với 4 mép biên (gây lãng phí
     2*sep theo cả W và L dù đề cho phép mảnh chạm mép vải). Ta chạy strip cao H_eff = W + 2*sep - 0,004 mm, kiểm độ
     rộng thật real_span <= L x W rồi tịnh tiến cứng toàn bộ bố cục vào [0, L] x [0, W] và kiểm strict validator.
  2. Chọn góc MRR4 có lọc riêng góc vừa biên (tự mở sang xoay tự do khi không góc nào vừa), tùy chọn khử đối xứng quay
     chính xác quanh trọng tâm diện tích (`sym_dedup`); căn tâm đa giác ở float64 trước khi nạp vào jagua-rs (f32).
  3. Leo thang có khung (bracketed escalation): thăm dò n_start có giới hạn thời gian + lùi tự động khi mật độ thấp;
     chặn overshoot khi bước nhảy > lo + 1 bằng thu hẹp khung mềm / nhị phân O(log); cấp trọn ngân sách ở đúng biên lo + 1.
  4. C2.1 — An toàn vòng đời & thời gian cứng: đồng hồ `time.monotonic()` thống nhất cha-con, mốc deadline tuyệt đối,
     kênh IPC không chặn (`Pipe(duplex=False)` + luồng đọc daemon trên tiến trình cha), chủ sở hữu phát tin đơn nhất
     và `pq.drain()` cuối ở tiến trình con, bảo toàn bất biến `incumbent` trước mọi lỗi ở lượt sau, và telemetry đầy đủ.
"""
from fractions import Fraction
import hashlib
import hmac
import json
import math
import multiprocessing as mp
import os
import queue
import threading
import time

# Không import validator/numpy/shapely ở top-level: tiến trình con `spawn` trên Windows/Linux chỉ cần `spyrrow`,
# cắt đáng kể thời gian spawn và RAM mỗi bước ladder.


MAX_ITEMS = 3000  # dữ liệu train: tối đa 1.428 mảnh ở cận trên; vượt trần => để solver dùng đường cũ
MAX_VERTICES = 50000  # giới hạn tổng số đỉnh đa giác/bộ để tiền xử lý cha không bao giờ ăn quá ngân sách
CIRCLE_SIDES = 64

STATUS_ACCEPTED = "ACCEPTED"
STATUS_COMPLETED_MISS = "COMPLETED_MISS"
STATUS_DEADLINE = "DEADLINE"
STATUS_NATIVE_ERROR = "NATIVE_ERROR"
STATUS_SYSTEM_ERROR = "SYSTEM_ERROR"
STATUS_CHILD_CRASH = "CHILD_CRASH"
STATUS_IPC_ERROR = "IPC_ERROR"
STATUS_VAL_ERROR = "VAL_ERROR"
STATUS_INVALID = "INVALID"
STATUS_SKIPPED = "SKIPPED"


class _PumpIPCError(Exception):
    """Lỗi nội bộ trong luồng pump / kênh pipe — KHÔNG được phân loại nhầm thành NATIVE_ERROR."""

    def __init__(self, msg, pipe_unsafe=False):
        super().__init__(msg)
        self.pipe_unsafe = pipe_unsafe


class _NativeSolverError(Exception):
    """Lỗi hình học/hướng xoay đã định danh rõ từ spyrrow có thể phục hồi bằng fallback `orient='free'`."""


class _SystemSolverError(Exception):
    """Lỗi runtime/hệ thống/dữ liệu từ spyrrow (thread-pool, OOM, đa giác lỗi, panic) — KHÔNG fallback `orient='free'`."""


def _is_recoverable_orient_error(exc):
    """Chỉ kích hoạt fallback `orient='free'` cho đúng lỗi không dựng được vị trí ban đầu của jagua-rs/sparrow,
    KHÔNG đánh đồng bất kỳ RuntimeError/ValueError hệ thống hay cấp phát bộ nhớ nào."""
    if not isinstance(exc, RuntimeError):
        return False
    msg = str(exc).strip().lower()
    return msg.startswith("could not construct an initial placement")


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


def _exact_rotational_symmetry(verts):
    """Kiểm tra đối xứng quay chính xác tuyệt đối (sai số 0) dùng số hữu tỉ `fractions.Fraction`:
    - Loại bỏ đỉnh trùng liên tiếp và đỉnh thẳng hàng tuyệt đối (`cross == 0` và cùng chiều).
    - Với mọi đa giác đơn bất biến dưới quay 90° hoặc 180°, tâm hộp bao `(min+max)/2` trùng khớp toán học tuyệt đối
      với trọng tâm diện tích (điểm bất động duy nhất của phép quay).
    - Khớp phép quay không sai số (`(-y, x)` cho 90°, `(-x, -y)` cho 180°) bằng so sánh bằng chính xác (`==`)
      trên một phép dịch vòng của dãy đỉnh. Mọi sai lệch bất đối xứng dù nhỏ tới 1e-15 mm đều trả 360."""
    def _exact_frac(v):
        # M1: giữ nguyên số nguyên chính xác vô hạn thay vì ép qua float64 làm sập tọa độ nguyên lớn
        if isinstance(v, int) and not isinstance(v, bool):
            return Fraction(v)
        return Fraction.from_float(float(v))

    pts = []
    for x, y in verts:
        p = (_exact_frac(x), _exact_frac(y))
        if not pts or p != pts[-1]:
            pts.append(p)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3:
        return 360

    clean = []
    m = len(pts)
    for i in range(m):
        x0, y0 = pts[(i - 1) % m]
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % m]
        dx1, dy1 = x1 - x0, y1 - y0
        dx2, dy2 = x2 - x1, y2 - y1
        if dx1 * dy2 - dy1 * dx2 == 0 and (dx1 * dx2 + dy1 * dy2) > 0:
            continue
        clean.append((x1, y1))
    k = len(clean)
    if k < 3:
        return 360

    area2 = sum(
        clean[i][0] * clean[(i + 1) % k][1] - clean[(i + 1) % k][0] * clean[i][1]
        for i in range(k)
    )
    if area2 == 0:
        return 360

    xs = [p[0] for p in clean]
    ys = [p[1] for p in clean]
    cx = (min(xs) + max(xs)) / 2
    cy = (min(ys) + max(ys)) / 2
    rel = [(x - cx, y - cy) for x, y in clean]

    def _matches_shift(rot):
        # KMP tuyến tính O(k): kiểm tra `rot` (độ dài k) có xuất hiện trong `rel + rel[:-1]` hay không,
        # loại hoàn toàn worst-case bậc hai O(k^2) với đa giác tuần hoàn hoặc đỉnh gần trùng (HIGH-1).
        pi = [0] * k
        j = 0
        for i in range(1, k):
            while j > 0 and rot[i] != rot[j]:
                j = pi[j - 1]
            if rot[i] == rot[j]:
                j += 1
                pi[i] = j
        j = 0
        n_text = 2 * k - 1
        for idx in range(n_text):
            cur = rel[idx] if idx < k else rel[idx - k]
            while j > 0 and cur != rot[j]:
                j = pi[j - 1]
            if cur == rot[j]:
                j += 1
                if j == k:
                    return True
        return False

    if _matches_shift([(-y, x) for x, y in rel]):
        return 90
    if _matches_shift([(-x, -y) for x, y in rel]):
        return 180
    return 360


def orientations(p, mode, L=None, W=None, sym_dedup=False):
    """Tập góc cho sparrow: free (None), ortho4, mrr4, mix8.
    - sym_dedup=True: loại bỏ góc trùng đối xứng quay chính xác (90° hoặc 180°) quanh trọng tâm diện tích.
    - Lọc riêng các góc vừa tấm L x W; nếu không có góc rời rạc nào vừa => tự mở sang xoay tự do (None)."""
    if mode == "free":
        return None
    if p.get("circle") or "radius" in p:
        return [0.0]
    verts = [tuple(map(float, v)) for v in p["vertices"]]
    o4 = {0.0, 90.0, 180.0, 270.0}
    if mode == "ortho4":
        base_angs = [0.0, 90.0, 180.0, 270.0]
    else:
        t = mrr_angle(verts)
        m_list = [round((t + 90.0 * k) % 360.0, 6) for k in range(4)]
        base_angs = sorted(set(m_list) | o4) if mode == "mix8" else m_list

    if sym_dedup:
        # M2: truyền tọa độ nguyên bản `p["vertices"]` vào `_exact_rotational_symmetry` để không mất độ chính xác số nguyên lớn
        sym = _exact_rotational_symmetry(p["vertices"])
        if sym in (90, 180):
            # Khử đúng các góc tương đương tuyệt đối modulo sym (hoạt động cho cả ortho4, mrr4 và mix8
            # trong khi vẫn giữ nguyên mọi góc lệch phân biệt của mix8)
            dedup = []
            seen_mod = []
            for deg in sorted(set(base_angs)):
                m_deg = deg % float(sym)
                if not any(abs(m_deg - s) < 1e-9 or abs(abs(m_deg - s) - sym) < 1e-9 for s in seen_mod):
                    seen_mod.append(m_deg)
                    dedup.append(deg)
            angs = sorted(dedup)
        else:
            angs = sorted(set(base_angs))
    else:
        angs = sorted(set(base_angs))

    if L is not None and W is not None:
        fitting = [deg for deg in angs if _angle_fits(verts, deg, L, W)]
        if not fitting:
            return None
        return fitting
    return angs


def _min_hull_width(verts):
    """Độ rộng nhỏ nhất theo mọi hướng của đa giác bằng thuật toán rotating calipers tuyến tính O(m) trên bao lồi."""
    from shapely.geometry import Polygon

    hull = Polygon(verts).convex_hull
    coords = list(hull.exterior.coords)[:-1] if hasattr(hull, "exterior") else []
    m = len(coords)
    if m < 3:
        return 0.0
    # Bảo đảm thứ tự ngược chiều kim đồng hồ (CCW) cho tích có hướng không âm
    area2 = sum(
        coords[i][0] * coords[(i + 1) % m][1] - coords[(i + 1) % m][0] * coords[i][1]
        for i in range(m)
    )
    if area2 < 0.0:
        coords.reverse()
    best = float("inf")
    j = 1
    for i in range(m):
        x0, y0 = coords[i]
        x1, y1 = coords[(i + 1) % m]
        ex, ey = x1 - x0, y1 - y0
        elen = math.hypot(ex, ey)
        if elen < 1e-12:
            continue
        cur = abs(ex * (coords[j][1] - y0) - ey * (coords[j][0] - x0))
        steps = 0
        while steps < m:
            jn = (j + 1) % m
            nxt = abs(ex * (coords[jn][1] - y0) - ey * (coords[jn][0] - x0))
            if nxt > cur:
                j = jn
                cur = nxt
                steps += 1
            else:
                break
        w = cur / elen
        if w < best:
            best = w
    return 0.0 if best == float("inf") else best


def _usable_dims(L, W, sep, wall_reclaim):
    """Kích thước hữu ích (usable_l, usable_w) đồng nhất giữa sàng lọc oversized, chuẩn bị góc và strip jagua-rs.
    Với wall_reclaim=True: trục W bị chặn bởi H_eff = W + 2*sep - 0,004 (hữu ích W - 0,004), còn trục L mở và chấp
    nhận real_span_x <= L + 1e-6 nên usable_l = L."""
    if wall_reclaim and sep > 0.004:
        return L, W - 0.004
    return L - 2.0 * sep, W - 2.0 * sep


def _has_oversized_circle(inp, sep=1.02, wall_reclaim=True, orient="mrr4"):
    """Kiểm tra nhanh nếu có hình tròn vượt chiều rộng hữu ích trong jagua-rs.
    - Trục cố định `W` (`usable_w`): bị chặn trực tiếp bởi đa giác ngoại tiếp 64 cạnh trong `jagua-rs`:
      với `orient='free'` độ rộng nhỏ nhất là 2*(r + 1e-6*cos(pi/64)), góc cố định `[0.0]` là 2*(r/cos(pi/64) + 1e-6).
    - Trục mở `L` (`usable_l`): khi `wall_reclaim=True`, điều kiện chấp nhận đo đúng đường kính tròn thật `2*r` (M2)."""
    L, W = float(inp["L"]), float(inp["W"])
    usable_l, usable_w = _usable_dims(L, W, sep, wall_reclaim)
    c_apo = math.cos(math.pi / CIRCLE_SIDES)
    for p in inp["pieces"]:
        if p.get("circle") or "radius" in p:
            r = float(p["radius"])
            span_w = (2.0 * (r + 1e-6 * c_apo)) if orient == "free" else (2.0 * (r / c_apo + 1e-6))
            span_l = (2.0 * r) if wall_reclaim else span_w
            if span_w > usable_w or span_l > usable_l:
                return True
    return False


def _has_oversized_polygon(inp, sep=1.02, wall_reclaim=True, deadline=None):
    """Kiểm tra bảo thủ bằng độ rộng bao lồi nhỏ nhất O(m): nếu mảnh không thể lọt H_eff ở bất kỳ góc nào => nhường C1."""
    L, W = float(inp["L"]), float(inp["W"])
    usable_l, usable_w = _usable_dims(L, W, sep, wall_reclaim)
    for p in inp["pieces"]:
        if deadline is not None and time.monotonic() >= deadline:
            return False
        if p.get("circle") or "radius" in p:
            continue
        verts = [tuple(map(float, v)) for v in p["vertices"]]
        mw = _min_hull_width(verts)
        if mw > usable_w + 1e-4 or mw > usable_l + 1e-4:
            return True
    return False


def _ub_inflated_est(inp, r=0.4999, deadline=None):
    """Ước lượng cận trên Minkowski chẩn đoán (KHÔNG dùng để cắt tỉa / dừng sớm vì buffer GEOS không chứng nhận số học).
    Bỏ qua nếu quá hạn `deadline` hoặc tổng số đỉnh quá lớn để không ăn vào ngân sách giải."""
    import validator
    from shapely.geometry import Polygon

    total_v = sum(len(p["vertices"]) for p in inp["pieces"] if "vertices" in p)
    if total_v > 2000:
        return None
    L, W = float(inp["L"]), float(inp["W"])
    eps = validator.EPS
    a_outer = (L + 2.0 * eps + 2.0 * r) * (W + 2.0 * eps + 2.0 * r)
    a_infl = 0.0
    for p in inp["pieces"]:
        if deadline is not None and time.monotonic() >= deadline:
            return None
        q = int(p["quantity"])
        if p.get("circle") or "radius" in p:
            a_infl += q * math.pi * (float(p["radius"]) + r) ** 2
        else:
            a_infl += q * Polygon(p["vertices"]).buffer(r, quad_segs=16).area
    if a_infl <= 1e-12:
        return 0
    return int(math.floor(a_outer / a_infl))


def _effective_strip_height(W, sep, wall_reclaim):
    """jagua-rs tự chừa `sep` ở cả mép dưới và mép trên => cấp W + 2*sep - 0,004 để mảnh thật dùng trọn khổ W."""
    if wall_reclaim and sep > 0.004:
        return W + 2.0 * sep - 0.004
    return W


def _make_inst(inp, n, orient, sep=1.02, wall_reclaim=True, sym_dedup=False, prepped=None):
    import spyrrow
    L, W = float(inp["L"]), float(inp["W"])
    H_eff = _effective_strip_height(W, sep, wall_reclaim)
    if prepped is not None:
        items = [
            spyrrow.Item(
                pid,
                shp,
                demand=n * qty,
                allowed_orientations=None if orient == "free" else angs,
            )
            for (pid, shp, _circ, _rad, qty, angs) in prepped
        ]
        return spyrrow.StripPackingInstance("x", strip_height=H_eff, items=items)
    usable_l, usable_w = _usable_dims(L, W, sep, wall_reclaim)
    items = [
        spyrrow.Item(
            p["id"],
            item_shape(p)[0],
            demand=n * int(p["quantity"]),
            allowed_orientations=orientations(p, orient, L=usable_l, W=usable_w, sym_dedup=sym_dedup),
        )
        for p in inp["pieces"]
    ]
    return spyrrow.StripPackingInstance("x", strip_height=H_eff, items=items)


def _is_fast_prep_safe(inp, max_total_verts=1000, max_piece_verts=256, max_pieces=64, max_coord_abs=1e9):
    """C3.1: chỉ chạy tiền xử lý in-process khi đầu vào có cấu trúc chuẩn, kích thước nhỏ/vừa và tọa độ thường.
    Mọi đầu vào lớn, đa giác nhiều đỉnh, tọa độ số nguyên siêu lớn hay bất thường đều đi qua `val_client.prep()`
    (tiến trình cô lập có hạn cứng kill được) để không bao giờ chặn tiến trình cha quá `prep_dl`."""
    if not isinstance(inp, dict):
        return False
    pieces = inp.get("pieces")
    if not isinstance(pieces, list) or len(pieces) > max_pieces:
        return False
    tv = 0
    for p in pieces:
        if not isinstance(p, dict):
            return False
        if p.get("circle") or "radius" in p:
            continue
        verts = p.get("vertices")
        if not isinstance(verts, (list, tuple)) or len(verts) > max_piece_verts:
            return False
        tv += len(verts)
        if tv > max_total_verts:
            return False
        for pt in verts:
            if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                return False
            x, y = pt[0], pt[1]
            if isinstance(x, bool) or isinstance(y, bool):
                return False
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                return False
            if isinstance(x, int) and x.bit_length() > 40:
                return False
            if isinstance(y, int) and y.bit_length() > 40:
                return False
            fx, fy = float(x), float(y)
            if not (math.isfinite(fx) and math.isfinite(fy)):
                return False
            if abs(fx) > max_coord_abs or abs(fy) > max_coord_abs:
                return False
    return True


def _prep_pieces(inp, orient, sep, wall_reclaim, sym_dedup=False, deadline=None):
    """Tiền tính hình học & góc xoay 1 lần ở tiến trình cha để tiến trình con không cần nạp shapely.
    Trả `None` nếu vượt `deadline` giữa các mảnh."""
    L, W = float(inp["L"]), float(inp["W"])
    usable_l, usable_w = _usable_dims(L, W, sep, wall_reclaim)
    out = []
    for p in inp["pieces"]:
        if deadline is not None and time.monotonic() >= deadline:
            return None
        shp, circ = item_shape(p)
        angs = orientations(p, orient, L=usable_l, W=usable_w, sym_dedup=sym_dedup)
        out.append((p["id"], shp, circ, float(p.get("radius") or 0.0), int(p["quantity"]), angs))
    return out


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


def _make_cfg(secs_i, workers, sep, seed, cfg_extra, expl_frac=None, early_termination=False):
    import spyrrow
    secs_i = max(1, int(secs_i))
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


def _safe_nonneg_float(val, default):
    """Đọc tham số số thực không âm hữu hạn an toàn (MEDIUM-3): `None`/bool -> mặc định; NaN/Inf/âm -> 0.0."""
    if val is None or isinstance(val, bool):
        return float(default)
    try:
        f = float(val)
    except (TypeError, ValueError):
        return float(default)
    if not math.isfinite(f) or f < 0.0:
        return 0.0
    return f


def _run_with_pump(inst, cfg, n, L, W, sep, wall_reclaim, meta_local, conn, t0_parent, init_sol=None,
                   on_solve_enter=None, meta_out=None, near_margin=0.0):
    """Chạy `inst.solve()` với tách biệt hoàn toàn khóa trạng thái (`state_lock` chỉ chạm RAM, không bao giờ gọi IPC)
    và phát tin đơn chủ sở hữu: `pump()` tự phát trong lúc giải; luồng chính chỉ xả `pq.drain()` cuối và phát nghiệm
    sau khi `th.join()` xác nhận `pump()` đã dừng hẳn (nếu `pump()` quá hạn -> ném `_PumpIPCError`, không treo khóa)."""
    import spyrrow

    RT_EXPL_FEAS = spyrrow.ReportType.ExplFeas
    RT_CMPR_FEAS = spyrrow.ReportType.CmprFeas
    RT_FINAL = spyrrow.ReportType.Final
    FEAS_ENUMS = (RT_EXPL_FEAS, RT_CMPR_FEAS, RT_FINAL)
    near_margin = _safe_nonneg_float(near_margin, 0.0)

    pq = spyrrow.ProgressQueue()
    done = threading.Event()
    state_lock = threading.Lock()
    state = {
        "closed": False,
        "wbest_valid_h": float("inf"),
        "w_emitted": float("inf"),
        "wfeas": float("inf"),
        "w_near_emitted": float("inf"),
        "last_prog_t": 0.0,
        "last_feas_t": 0.0,
        "last_near_t": 0.0,
        "n_feas_events": 0,
        "first_expl_feas": None,
        "first_cmpr_feas": None,
        "native_solve_entered": None,
        "sent_enter_meta": False,
        "native_solve_returned": None,
        "native_solve_s": None,
        "native_solve_ok": False,
        "saw_native_final_report": False,
        "n_w_suppressed": 0,
        "pump_ipc_err": None,
        "pump_compute_err": None,
    }

    def _msg_meta_locked(is_final=False, feas_emitted_t=None, feas_observed_t=None, returned_sol_emitted=False):
        md = {
            "first_expl_feas": state["first_expl_feas"],
            "first_cmpr_feas": state["first_cmpr_feas"],
            "n_feas": state["n_feas_events"],
            "native_solve_entered": state["native_solve_entered"],
            # M2: chỉ đánh dấu `is_final=True` khi thực sự nhận được `ReportType.Final` từ native ProgressQueue
            "is_final": bool(is_final or state["saw_native_final_report"]),
            "returned_sol_emitted": bool(returned_sol_emitted),
            "n_w_suppressed": int(state["n_w_suppressed"]),
        }
        if math.isfinite(state["wbest_valid_h"]):
            md["native_min_w"] = float(state["wbest_valid_h"])
        if feas_emitted_t is not None:
            md["feas_emitted_t"] = feas_emitted_t
        if feas_observed_t is not None:
            md["feas_observed_t"] = feas_observed_t
        if state["native_solve_returned"] is not None:
            md["solve_returned"] = state["native_solve_returned"]
            md["native_solve_ok"] = bool(state["native_solve_ok"])
        if state["native_solve_s"] is not None:
            md["native_solve_s"] = state["native_solve_s"]
        return md

    def _collect_msgs_locked(events, force_emit_feas=False):
        """Thu thập danh sách bản tin cần gửi trong RAM dưới `state_lock` (tuyệt đối không gọi `conn.send()` ở đây).
        H1: `ReportType.Final` và tail drain (`force_emit_feas=True`) luôn được miễn bộ tiết lưu 0,5s / 1e-4 mm."""
        msgs = []
        if state["closed"]:
            return msgs
        # MEDIUM-2: gộp tối đa 1 ứng viên `near` ngắn nhất trong cả batch `events` để tránh tràn pipe / drain_truncated
        best_batch_near = None  # (w_val, sol_obj, is_fin, now_ts)
        for rt, sol in events:
            if rt not in FEAS_ENUMS:
                continue
            now = time.monotonic()
            rel = round(now - t0_parent, 3)
            state["n_feas_events"] += 1
            if rt == RT_EXPL_FEAS and state["first_expl_feas"] is None:
                state["first_expl_feas"] = rel
            elif rt == RT_CMPR_FEAS and state["first_cmpr_feas"] is None:
                state["first_cmpr_feas"] = rel
            is_fin = (rt == RT_FINAL)
            if is_fin:
                state["saw_native_final_report"] = True

            if wall_reclaim:
                sx, sy = _real_span(sol.placed_items, meta_local)
                if sy > W + 1e-6:
                    continue
                improved_native = (sx < state["wbest_valid_h"])
                if improved_native:
                    state["wbest_valid_h"] = sx
                if sx > L + 1e-6:
                    if sx < state["w_emitted"] - 1e-6:
                        state["w_emitted"] = sx
                        state["last_prog_t"] = now
                        msgs.append(("prog", n, sx, _msg_meta_locked(is_final=is_fin)))
                    elif improved_native:
                        state["n_w_suppressed"] += 1
                    if near_margin > 0.0 and sx <= L + near_margin and sx < state["w_near_emitted"] - 1e-4:
                        if best_batch_near is None or sx < best_batch_near[0]:
                            best_batch_near = (sx, sol, is_fin, now)
                if sx <= L + 1e-6:
                    if is_fin or force_emit_feas or sx < state["wfeas"] - 1e-4 or now - state["last_feas_t"] >= 0.5:
                        state["wfeas"] = min(state["wfeas"], sx)
                        state["w_emitted"] = min(state["w_emitted"], sx)
                        state["last_feas_t"] = now
                        msgs.append((
                            "feas", n, sx,
                            [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items],
                            _msg_meta_locked(
                                is_final=is_fin,
                                feas_observed_t=round(now - t0_parent, 4),
                                feas_emitted_t=round(time.monotonic() - t0_parent, 4),
                            ),
                        ))
                    elif improved_native:
                        state["n_w_suppressed"] += 1
                continue

            sw = float(sol.width)
            improved_native = (sw < state["wbest_valid_h"])
            if improved_native:
                state["wbest_valid_h"] = sw
            if sw > L:
                if sw < state["w_emitted"] - 1e-6:
                    state["w_emitted"] = sw
                    state["last_prog_t"] = now
                    msgs.append(("prog", n, sw, _msg_meta_locked(is_final=is_fin)))
                elif improved_native:
                    state["n_w_suppressed"] += 1
                if near_margin > 0.0 and sw <= L + near_margin and sw < state["w_near_emitted"] - 1e-4:
                    if best_batch_near is None or sw < best_batch_near[0]:
                        best_batch_near = (sw, sol, is_fin, now)
            if sw <= L:
                if is_fin or force_emit_feas or sw < state["wfeas"] - 1e-4 or now - state["last_feas_t"] >= 0.5:
                    state["wfeas"] = min(state["wfeas"], sw)
                    state["w_emitted"] = min(state["w_emitted"], sw)
                    state["last_feas_t"] = now
                    msgs.append((
                        "feas", n, sw,
                        [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items],
                        _msg_meta_locked(
                            is_final=is_fin,
                            feas_observed_t=round(now - t0_parent, 4),
                            feas_emitted_t=round(time.monotonic() - t0_parent, 4),
                        ),
                    ))
                elif improved_native:
                    state["n_w_suppressed"] += 1
        if best_batch_near is not None:
            bn_w, bn_sol, bn_fin, bn_now = best_batch_near
            should_near = (
                state["w_near_emitted"] == float("inf")
                or bn_fin
                or bn_w < state["w_near_emitted"] - 0.5
                or ((force_emit_feas or (bn_now - state["last_near_t"] >= 1.0)) and bn_w < state["w_near_emitted"] - 0.05)
            )
            if should_near:
                state["w_near_emitted"] = bn_w
                state["last_near_t"] = bn_now
                msgs.append((
                    "near", n, bn_w,
                    [(pi.id, pi.rotation, pi.translation) for pi in bn_sol.placed_items],
                    _msg_meta_locked(is_final=bn_fin),
                ))
        return msgs

    def _send_with_ts(m):
        # Đóng dấu `feas_emitted_t` ngay sát `conn.send()` để tách bạch độ trễ IPC với độ trễ dựng batch (M3)
        if isinstance(m, tuple) and len(m) >= 5 and m[0] == "feas" and isinstance(m[4], dict):
            m[4]["feas_emitted_t"] = round(time.monotonic() - t0_parent, 4)
        conn.send(m)

    pump_started = threading.Event()
    pump_go = threading.Event()

    def pump():
        try:
            pump_started.set()
            while not done.is_set() and not pump_go.is_set():
                pump_go.wait(0.05)
            while not done.is_set():
                try:
                    events = pq.drain()
                    if events:
                        with state_lock:
                            msgs = _collect_msgs_locked(events)
                    else:
                        msgs = ()
                except BaseException as ce:
                    # H1: tách biệt lỗi tính toán (`_real_span` / giải nén nghiệm) khỏi lỗi truyền tải IPC!
                    with state_lock:
                        state["pump_compute_err"] = f"{type(ce).__name__}: {ce}"
                        state["closed"] = True
                    return
                for m in msgs:
                    try:
                        _send_with_ts(m)
                    except BaseException as ie:
                        with state_lock:
                            state["pump_ipc_err"] = f"{type(ie).__name__}: {ie}"
                            state["closed"] = True
                        return
                done.wait(0.05)
        except BaseException as e:
            with state_lock:
                state["pump_compute_err"] = f"{type(e).__name__}: {e}"
                state["closed"] = True

    sol = None
    solve_exc = None
    pump_stuck = False
    # H1: khởi chạy luồng `pump()` và chờ `pump_started` TRƯỚC khi gửi xác nhận `native_solve_entered`.
    # Luồng `pump()` dừng ở `pump_go.wait()` nên luồng chính vẫn là chủ sở hữu duy nhất của `conn` khi gửi
    # đồng bộ `native_solve_entered`, rồi gọi `pump_go.set()` và vào thẳng `inst.solve()` (tách sạch `t_native_start`).
    th = threading.Thread(target=pump, daemon=True)
    try:
        th.start()
    except Exception as e:
        raise _PumpIPCError(f"pump_thread_start: {type(e).__name__}: {e}") from e
    if not pump_started.wait(1.0):
        done.set()
        pump_go.set()
        raise _PumpIPCError("pump_thread_not_started", pipe_unsafe=True)

    try:
        t_intent = time.monotonic()
        rel_intent = round(t_intent - t0_parent, 3)
        with state_lock:
            state["sent_enter_meta"] = True
        if meta_out is not None:
            meta_out["solve_entry_intent_t"] = rel_intent
        try:
            if on_solve_enter is not None:
                on_solve_enter(rel_intent)
            else:
                conn.send(("meta", n, 0, {"solve_entry_intent_t": rel_intent}))
        except BaseException as me:
            if isinstance(me, _PumpIPCError):
                raise
            raise _PumpIPCError(f"meta_enter_emit: {type(me).__name__}: {me}") from me

        t_native_start = time.monotonic()
        rel_native_start = round(t_native_start - t0_parent, 3)
        with state_lock:
            state["native_solve_entered"] = rel_native_start
        if meta_out is not None:
            meta_out["native_solve_entered"] = rel_native_start
            meta_out["solve_entered"] = rel_native_start
    except BaseException as pre_e:
        done.set()
        pump_go.set()
        th.join(0.2)
        if isinstance(pre_e, _PumpIPCError):
            if th.is_alive():
                pre_e.pipe_unsafe = True
            raise
        if th.is_alive():
            raise _PumpIPCError(f"pre_solve_setup: {type(pre_e).__name__}: {pre_e}", pipe_unsafe=True) from pre_e
        raise

    # H1: đặt `pump_go.set()` BÊN TRONG khối `try` bảo vệ `inst.solve()` để mọi ngoại lệ sau khi giải phóng pump
    # đều đi qua `finally` dừng/join pump và xác lập chính xác quyền sở hữu `conn` (`pump_stuck` -> `pipe_unsafe`).
    meta_upd_err = None
    try:
        pump_go.set()
        sol = inst.solve(cfg, progress=pq, initial_solution=init_sol)
    except BaseException as e:
        if _is_recoverable_orient_error(e):
            solve_exc = _NativeSolverError(f"{type(e).__name__}: {e}")
        else:
            solve_exc = _SystemSolverError(f"{type(e).__name__}: {e}")
    finally:
        # M1: bọc cập nhật siêu dữ liệu hậu `inst.solve()` riêng với khối `finally` dừng/join pump bắt buộc
        # để không một ngoại lệ nào làm bỏ qua việc thu hồi quyền sở hữu `conn` (`pump_stuck` -> `pipe_unsafe`).
        try:
            t_exit = time.monotonic()
            rel_exit = round(t_exit - t0_parent, 3)
            dur_s = round(max(0.0, t_exit - t_native_start), 3)
            ok_ret = (solve_exc is None)
            with state_lock:
                state["native_solve_returned"] = rel_exit
                state["native_solve_s"] = dur_s
                state["native_solve_ok"] = ok_ret
            if meta_out is not None:
                meta_out["solve_returned"] = rel_exit
                meta_out["native_solve_s"] = dur_s
                meta_out["native_solve_ok"] = ok_ret
        except BaseException as me:
            meta_upd_err = me
        finally:
            done.set()
            pump_go.set()
            th.join(5.0)
            if th.is_alive():
                # Pump bị treo (vd conn.send chặn do đầu đọc dừng): khóa closed=True ngay (không chờ khóa I/O)
                # và KHÔNG chạm `conn` từ luồng chính để tránh ghi đồng thời hoặc treo vô hạn.
                pump_stuck = True
                with state_lock:
                    state["closed"] = True
                    if state["pump_ipc_err"] is None:
                        state["pump_ipc_err"] = "pump_join_timeout"
            else:
                # Pump đã thoát hoàn toàn => luồng chính là chủ sở hữu duy nhất của cả state và conn.
                tail_msgs = []
                with state_lock:
                    if not state["closed"]:
                        try:
                            # H1: miễn tiết lưu ở vòng xả đuôi cuối để không bỏ sót ứng viên khả thi khác biệt cuối cùng
                            tail_msgs = _collect_msgs_locked(pq.drain(), force_emit_feas=True)
                        except BaseException as ce:
                            if state["pump_compute_err"] is None:
                                state["pump_compute_err"] = f"{type(ce).__name__}: {ce}"
                    state["closed"] = True
                if tail_msgs and state["pump_ipc_err"] is None and state["pump_compute_err"] is None:
                    try:
                        for m in tail_msgs:
                            _send_with_ts(m)
                    except BaseException as ie:
                        with state_lock:
                            if state["pump_ipc_err"] is None:
                                state["pump_ipc_err"] = f"tail_emit: {type(ie).__name__}: {ie}"

    # H1: tách rạch ròi lỗi vận chuyển IPC (`_PumpIPCError` -> STATUS_IPC_ERROR) với lỗi tính toán trong pump
    # (`_SystemSolverError` -> STATUS_SYSTEM_ERROR, giữ nguyên trong ITT và không kích hoạt fallback orient="free").
    if state["pump_ipc_err"] is not None:
        raise _PumpIPCError(f"pump_ipc: {state['pump_ipc_err']}", pipe_unsafe=pump_stuck)
    if meta_upd_err is not None:
        raise _SystemSolverError(f"post_solve_meta: {type(meta_upd_err).__name__}: {meta_upd_err}") from meta_upd_err
    if state["pump_compute_err"] is not None:
        raise _SystemSolverError(f"pump_compute: {state['pump_compute_err']}")

    if solve_exc is not None:
        raise solve_exc

    # Pump đã dừng hẳn => tách bạch xây dựng kết quả cuối (`_SystemSolverError`, H1) với truyền tải (`_PumpIPCError`).
    try:
        final_msg = None
        final_near_msg = None
        with state_lock:
            # M3: cập nhật `wbest_valid_h` TRƯỚC khi gọi `_msg_meta_locked()` để `native_min_w` phản ánh cả cải thiện cuối
            if wall_reclaim:
                sx, sy = _real_span(sol.placed_items, meta_local)
                if sy <= W + 1e-6:
                    if sx < state["wbest_valid_h"]:
                        state["wbest_valid_h"] = sx
                    fin_md = _msg_meta_locked(is_final=False, returned_sol_emitted=True)
                    if sx <= L + 1e-6:
                        final_msg = (
                            "feas", n, sx,
                            [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items],
                            fin_md,
                        )
                    else:
                        final_msg = ("prog", n, state["wbest_valid_h"], fin_md)
                        if near_margin > 0.0 and sx <= L + near_margin and sx < state["w_near_emitted"] - 1e-4:
                            state["w_near_emitted"] = sx
                            final_near_msg = (
                                "near", n, sx,
                                [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items],
                                fin_md,
                            )
                elif math.isfinite(state["wbest_valid_h"]):
                    # M3 + L1: vẫn phát độ rộng lịch sử tốt nhất hợp lệ theo chiều cao nếu nghiệm trả về vượt biên W,
                    # nhưng KHÔNG gán `returned_sol_emitted=True` vì bản thân nghiệm trả về không được phát.
                    fin_md = _msg_meta_locked(is_final=False, returned_sol_emitted=False)
                    final_msg = ("prog", n, state["wbest_valid_h"], fin_md)
                best_h = state["wbest_valid_h"]
            else:
                sw = float(sol.width)
                if sw < state["wbest_valid_h"]:
                    state["wbest_valid_h"] = sw
                fin_md = _msg_meta_locked(is_final=False, returned_sol_emitted=True)
                if sw <= L:
                    final_msg = (
                        "feas", n, sw,
                        [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items],
                        fin_md,
                    )
                else:
                    final_msg = ("prog", n, state["wbest_valid_h"], fin_md)
                    if near_margin > 0.0 and sw <= L + near_margin and sw < state["w_near_emitted"] - 1e-4:
                        state["w_near_emitted"] = sw
                        final_near_msg = (
                            "near", n, sw,
                            [(pi.id, pi.rotation, pi.translation) for pi in sol.placed_items],
                            fin_md,
                        )
                best_h = state["wbest_valid_h"]
    except BaseException as ce:
        raise _SystemSolverError(f"final_build: {type(ce).__name__}: {ce}") from ce

    try:
        if final_near_msg is not None:
            _send_with_ts(final_near_msg)
        if final_msg is not None:
            _send_with_ts(final_msg)
        return sol, best_h, state
    except BaseException as ie:
        raise _PumpIPCError(f"final_emit: {type(ie).__name__}: {ie}") from ie


def _child(inp, n, step_deadline, t0_parent, workers, sep, seed, conn, orient="mrr4", opts=None):
    import spyrrow
    opts = opts or {}
    t_child_enter = time.monotonic()
    L, W = float(inp["L"]), float(inp["W"])
    wall_reclaim = bool(opts.get("wall_reclaim", True))
    sym_dedup = bool(opts.get("sym_dedup", False))
    finish_pad = float(opts.get("finish_pad", 0.0))
    early_term = bool(opts.get("early_termination", False))
    conc = opts.get("conc")
    poly_simpl = opts.get("poly_simpl", 0.001)
    expl_frac = opts.get("expl_frac")
    iter_lim = opts.get("iter_no_imprv_limit")
    strike_lim = opts.get("strike_limit")
    n_cont = opts.get("n_container_samples")
    n_foc = opts.get("n_focussed_samples")
    ws_free = bool(opts.get("ws_free", False)) and orient != "free"
    ws_frac = float(opts.get("ws_frac", 0.65))
    ws_exact = bool(opts.get("ws_exact", False))
    ws_et = bool(opts.get("ws_et", False))
    _slp_s_child = _safe_nonneg_float(opts.get("slp_max_s"), 1.8)
    slp_near_margin = (
        _safe_nonneg_float(opts.get("slp_max_margin"), 45.0)
        if (bool(opts.get("slp_rescue", False)) and _slp_s_child > 0.0)
        else 0.0
    )

    cfg_extra = {}
    if conc is not None:
        cfg_extra["narrow_concavity_cutoff"] = tuple(conc)
    if poly_simpl != 0.001:
        cfg_extra["poly_simpl_tolerance"] = poly_simpl
    if iter_lim is not None:
        cfg_extra["iter_no_imprv_limit"] = int(iter_lim)
    if strike_lim is not None:
        cfg_extra["strike_limit"] = int(strike_lim)
    if n_cont is not None:
        cfg_extra["n_container_samples"] = int(n_cont)
    if n_foc is not None:
        cfg_extra["n_focussed_samples"] = int(n_foc)

    meta = {
        "child_entered": round(t_child_enter - t0_parent, 3),
        "rem_at_child_enter": round(step_deadline - t_child_enter, 3),
        "rem_at_child_enter_raw": float(step_deadline - t_child_enter),
        "treatment_phase_started": True,
        "instance_ready": None,
        "solve_entered": None,
        "solve_returned": None,
        "native_solve_s": None,
        "configured_secs": 0,
        "expl_secs": None,
        "cmpr_secs": None,
    }

    pipe_unsafe = False

    def _child_send(msg, tag):
        """M4: mọi lỗi gửi IPC trực tiếp từ tiến trình con đều ném `_PumpIPCError` -> `STATUS_IPC_ERROR`,
        không để rơi vào `STATUS_SYSTEM_ERROR` làm nhiễu thống kê lỗi động cơ."""
        try:
            conn.send(msg)
        except BaseException as ie:
            raise _PumpIPCError(f"{tag}: {type(ie).__name__}: {ie}") from ie

    try:
        # H2: phát mốc bắt đầu giai đoạn khởi tạo phụ thuộc tham số TRƯỚC `_make_inst()` để E21 phân tách
        # chính xác lỗi khởi động hạ tầng (trước điều trị) với lỗi/hết giờ trong xây dựng cấu hình điều trị.
        _child_send(("meta", n, 0, {
            "child_entered": meta["child_entered"],
            "rem_at_child_enter": meta["rem_at_child_enter"],
            "rem_at_child_enter_raw": meta["rem_at_child_enter_raw"],
            "treatment_phase_started": True,
        }), "child_enter_emit")
        prepped = opts.get("_prepped")
        if prepped is not None:
            meta_local = {pid: (shp, circ, rad) for (pid, shp, circ, rad, _qty, _angs) in prepped}
        else:
            meta_local = {
                p["id"]: (*item_shape(p), float(p.get("radius") or 0.0))
                for p in inp["pieces"]
            }
        sep1 = float(opts.get("ws_sep1", sep)) if ws_free else sep
        try:
            inst1 = _make_inst(inp, n, orient, sep=sep1, wall_reclaim=wall_reclaim, sym_dedup=sym_dedup, prepped=prepped)
        except BaseException as e:
            if _is_recoverable_orient_error(e):
                raise _NativeSolverError(f"{type(e).__name__}: {e}") from e
            raise _SystemSolverError(f"{type(e).__name__}: {e}") from e
        t_inst_ready = time.monotonic()
        meta["instance_ready"] = round(t_inst_ready - t0_parent, 3)

        rem_now = step_deadline - t_inst_ready
        meta["rem_before_pad"] = round(rem_now, 3)
        meta["rem_before_pad_raw"] = float(rem_now)
        configured = int(math.floor(rem_now - finish_pad))
        if configured < 1:
            _child_send(("skipped", n, round(rem_now, 3), meta), "skipped_emit")
            return

        meta["configured_secs"] = configured

        def _emit_solve_enter(t_rel_intent):
            meta["solve_entry_intent_t"] = t_rel_intent
            _child_send(("meta", n, configured, dict(meta)), "meta_emit")

        if not ws_free or configured < 12:
            if expl_frac is not None and configured >= 2:
                e_s = max(1, min(configured - 1, int(round(configured * expl_frac))))
                meta["expl_secs"] = e_s
                meta["cmpr_secs"] = max(1, configured - e_s)
            cfg1 = _make_cfg(configured, workers, sep1, seed, cfg_extra, expl_frac=expl_frac, early_termination=early_term)
            _, eff_w, st = _run_with_pump(
                inst1, cfg1, n, L, W, sep1, wall_reclaim, meta_local, conn, t0_parent,
                on_solve_enter=_emit_solve_enter, meta_out=meta, near_margin=slp_near_margin,
            )
            meta["solve_entered"] = st["native_solve_entered"]
            meta["solve_returned"] = st["native_solve_returned"]
            meta["native_solve_s"] = st["native_solve_s"]
            meta.update(first_expl_feas=st["first_expl_feas"], first_cmpr_feas=st["first_cmpr_feas"], n_feas=st["n_feas_events"])
            _child_send(("end", n, eff_w, meta), "end_emit")
            return

        # Lộ trình 2 pha tùy chọn (tắt theo mặc định sau kết quả E18b/E18c)
        t1 = max(2, int(round(configured * ws_frac)))
        cfg1 = _make_cfg(t1, workers, sep1, seed, cfg_extra, expl_frac=expl_frac, early_termination=ws_et)
        sol1, eff_w1, st1 = _run_with_pump(
            inst1, cfg1, n, L, W, sep1, wall_reclaim, meta_local, conn, t0_parent,
            on_solve_enter=_emit_solve_enter, meta_out=meta, near_margin=slp_near_margin,
        )
        meta["solve_entered"] = st1["native_solve_entered"]
        meta["solve_returned"] = st1["native_solve_returned"]
        meta["native_solve_s"] = st1["native_solve_s"]
        if eff_w1 <= L + 1e-6:
            meta.update(first_expl_feas=st1["first_expl_feas"], first_cmpr_feas=st1["first_cmpr_feas"], n_feas=st1["n_feas_events"])
            _child_send(("end", n, eff_w1, meta), "end_p1_emit")
            return

        rem2 = int(math.floor(step_deadline - time.monotonic() - finish_pad))
        if rem2 < 2:
            meta.update(first_expl_feas=st1["first_expl_feas"], first_cmpr_feas=st1["first_cmpr_feas"], n_feas=st1["n_feas_events"])
            _child_send(("end", n, eff_w1, meta), "end_rem2_emit")
            return

        e2_frac = float(opts.get("ws_e2_frac", 0.2))
        sep2 = float(opts.get("ws_sep2", max(1.003, round(sep1 - 0.002, 4))))
        inst2 = _make_inst(inp, n, "free", sep=sep2 if ws_exact else sep1, wall_reclaim=wall_reclaim, prepped=prepped)
        eff_w2 = eff_w1
        n_feas_total = st1["n_feas_events"]
        acc_native_s = float(st1["native_solve_s"] or 0.0)
        try:
            # M1/M2: xóa cả `native_solve_ok` phía con + cộng dồn thời lượng mọi pha (kể cả pha lỗi trước retry)
            meta["solve_returned"] = None
            meta["native_solve_s"] = None
            meta["native_solve_ok"] = False
            _child_send(("meta", n, configured, {"phase2_started": True}), "phase2_meta_emit")
            extra2 = dict(poly_simpl_tolerance=None, narrow_concavity_cutoff=None) if ws_exact else cfg_extra
            cfg2 = _make_cfg(rem2, workers, sep2 if ws_exact else sep1, seed + 100, extra2, expl_frac=e2_frac)
            meta_p2 = {}
            try:
                _, eff_w2, st2 = _run_with_pump(
                    inst2, cfg2, n, L, W, sep2 if ws_exact else sep1, wall_reclaim, meta_local, conn, t0_parent,
                    init_sol=sol1, meta_out=meta_p2, near_margin=slp_near_margin,
                )
            finally:
                if meta_p2.get("native_solve_s") is not None:
                    acc_native_s += float(meta_p2["native_solve_s"])
                if meta_p2.get("solve_returned") is not None:
                    meta["solve_returned"] = meta_p2["solve_returned"]
                meta["native_solve_s"] = round(acc_native_s, 3)
                meta["native_solve_ok"] = bool(meta_p2.get("native_solve_ok", False))
            n_feas_total += st2["n_feas_events"]
        except _NativeSolverError:
            rem3 = int(math.floor(step_deadline - time.monotonic() - finish_pad))
            # M4: KHÔNG nuốt `_NativeSolverError` thành `COMPLETED_MISS` khi hết thời gian retry hoặc lần retry cũng lỗi
            if rem3 < 1:
                raise
            inst2b = _make_inst(inp, n, "free", sep=sep2, wall_reclaim=wall_reclaim, prepped=prepped)
            meta_p2b = {}
            try:
                cfg2b = _make_cfg(rem3, workers, sep2, seed + 100,
                                  dict(poly_simpl_tolerance=None, narrow_concavity_cutoff=None), expl_frac=e2_frac)
                _, eff_w2, st2b = _run_with_pump(
                    inst2b, cfg2b, n, L, W, sep2, wall_reclaim, meta_local, conn, t0_parent,
                    init_sol=sol1, meta_out=meta_p2b, near_margin=slp_near_margin,
                )
                n_feas_total += st2b["n_feas_events"]
            finally:
                if meta_p2b.get("native_solve_s") is not None:
                    acc_native_s += float(meta_p2b["native_solve_s"])
                if meta_p2b.get("solve_returned") is not None:
                    meta["solve_returned"] = meta_p2b["solve_returned"]
                meta["native_solve_s"] = round(acc_native_s, 3)
                meta["native_solve_ok"] = bool(meta_p2b.get("native_solve_ok", False))
        meta["n_feas"] = n_feas_total
        _child_send(("end", n, min(eff_w1, eff_w2), meta), "end_p2_emit")
    except _PumpIPCError as e:
        pipe_unsafe = bool(getattr(e, "pipe_unsafe", False))
        if not pipe_unsafe:
            try:
                conn.send(("err", n, STATUS_IPC_ERROR, f"{type(e).__name__}: {e}", meta))
            except Exception:
                pass
    except _NativeSolverError as e:
        try:
            conn.send(("err", n, STATUS_NATIVE_ERROR, str(e), meta))
        except Exception:
            pass
    except _SystemSolverError as e:
        try:
            conn.send(("err", n, STATUS_SYSTEM_ERROR, str(e), meta))
        except Exception:
            pass
    except BaseException as e:
        # H1: ngoại lệ tính toán/hệ thống tổng quát trong tiến trình con là `STATUS_SYSTEM_ERROR`, KHÔNG gán `STATUS_IPC_ERROR`
        try:
            conn.send(("err", n, STATUS_SYSTEM_ERROR, f"{type(e).__name__}: {e}", meta))
        except Exception:
            pass
    finally:
        # H1: không gọi `conn.close()` khi `pipe_unsafe=True` (luồng pump còn sống/đang giữ `conn`)
        if not pipe_unsafe:
            try:
                conn.close()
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


def _start_proc_bounded(pr, deadline):
    """Khởi chạy `pr.start()` trong luồng daemon có giới hạn thời gian cứng `deadline`;
    nếu vượt hạn => trả `(False, 'start_timeout')` và tự kill tiến trình con nếu sau đó nó kịp có PID."""
    rem = max(0.0, deadline - time.monotonic()) if deadline is not None else 10.0
    if rem <= 0.0:
        return False, "start_deadline_expired"
    ev = threading.Event()
    timed_out = threading.Event()
    err = []

    def _run():
        try:
            pr.start()
            if timed_out.is_set() and pr.is_alive():
                try:
                    pr.kill()
                except OSError:
                    pass
        except BaseException as e:
            err.append(e)
        finally:
            ev.set()

    try:
        th = threading.Thread(target=_run, daemon=True)
        th.start()
    except Exception as e:
        return False, f"start_thread:{type(e).__name__}: {e}"

    if not ev.wait(timeout=rem):
        timed_out.set()
        try:
            if pr.pid is not None and pr.is_alive():
                pr.kill()
        except Exception:
            pass
        return False, "start_timeout"
    if err:
        return False, f"{type(err[0]).__name__}: {err[0]}"
    return True, None


def _vcheck_out_proc(req_r, res_w):
    """Tiến trình con kiểm định 1 dict nghiệm (nhận `(inp, out_obj, verify_serialized)` qua pipe `req_r`
    thay vì nhét `out_obj` hàng MB vào `Process(args=...)` gây chặn ống bootstrap Windows spawn, H4/H2)."""
    try:
        inp, out_obj, verify_serialized = req_r.recv()
        from validator import check as vcheck, load_json_strict
        rep = vcheck(inp, out_obj)
        if verify_serialized and rep["valid"] and int(rep["n_strict"]) > 0:
            n_s = int(rep["n_strict"])
            for maker in (lambda: _round_out_9(out_obj), lambda: out_obj):
                try:
                    raw_s = json.dumps(maker(), allow_nan=False)
                    rep_s = vcheck(inp, load_json_strict(raw_s))
                    if rep_s["valid"] and int(rep_s["n_strict"]) == n_s:
                        rep["verified_json"] = raw_s
                        break
                except Exception:
                    continue
        res_w.send((rep, None))
    except BaseException as e:
        try:
            res_w.send((None, f"{type(e).__name__}: {e}"))
        except Exception:
            pass
    finally:
        for c in (req_r, res_w):
            try:
                c.close()
            except Exception:
                pass


def bounded_vcheck_out(inp, out_obj, deadline, verify_serialized=False):
    """Kiểm định 1 dict `out_obj` với hạn cứng `deadline` (kill con ngay khi quá hạn). Trả `(rep_or_None, err_or_None)`."""
    if time.monotonic() >= deadline:
        return None, "vcheck_out_deadline"
    ctx = mp.get_context("spawn")
    req_r = req_w = res_r = res_w = None
    pr = None
    try:
        req_r, req_w = ctx.Pipe(duplex=False)
        res_r, res_w = ctx.Pipe(duplex=False)
        pr = ctx.Process(target=_vcheck_out_proc, args=(req_r, res_w), daemon=True)
        ok, err = _start_proc_bounded(pr, deadline)
        if not ok:
            for c in (req_w, res_r):
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass
            return None, f"vcheck_out_start:{err}"
    except Exception as e:
        # H3: chuyển ngoại lệ tạo pipe/tiến trình thành lỗi kiểm định có thể hồi phục,
        # không làm vỡ `select_valid()` và hủy toàn bộ checkpoint C1 đã thu thập!
        for c in (req_w, res_r):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
        return None, f"vcheck_out_setup:{type(e).__name__}: {e}"
    finally:
        for c in (req_r, res_w):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
    box = {}
    ev = threading.Event()

    def _rpc():
        try:
            req_w.send((inp, out_obj, bool(verify_serialized)))
            box["reply"] = res_r.recv()
        except BaseException as e:
            box["err"] = e
        finally:
            ev.set()

    try:
        try:
            threading.Thread(target=_rpc, daemon=True).start()
        except Exception as e:
            return None, f"vcheck_out_thread:{type(e).__name__}: {e}"
        rem = max(0.0, deadline - time.monotonic())
        if not ev.wait(timeout=rem):
            return None, "vcheck_out_timeout"
        if "err" in box:
            return None, f"vcheck_out_ipc:{type(box['err']).__name__}: {box['err']}"
        if time.monotonic() > deadline:
            return None, "vcheck_out_overtime"
        return box["reply"]
    finally:
        for c in (req_w, res_r):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
        if pr is not None:
            try:
                if pr.is_alive():
                    pr.kill()
                pr.join(min(0.05, max(0.0, deadline - time.monotonic())))
            except Exception:
                pass


def _vcheck_file_proc(inp, tmp_path, res_w):
    """Tiến trình con kiểm lại file JSON tạm (dùng bởi `solver.dump()` khi có hạn cứng `deadline`)."""
    try:
        from validator import check as vcheck, load_json_strict
        with open(tmp_path, encoding="utf-8") as f:
            rep = vcheck(inp, load_json_strict(f.read()))
        res_w.send((bool(rep["valid"]), int(rep["n_strict"]), None))
    except BaseException as e:
        try:
            res_w.send((False, 0, f"{type(e).__name__}: {e}"))
        except Exception:
            pass
    finally:
        try:
            res_w.close()
        except Exception:
            pass


def bounded_vcheck_file(inp, tmp_path, deadline):
    """Kiểm định file JSON tạm với hạn cứng tuyệt đối `deadline` (kill tiến trình con ngay khi quá hạn).
    Trả `(valid, n_strict, err_or_None)`."""
    if time.monotonic() >= deadline:
        return False, 0, "dump_vcheck_deadline"
    ctx = mp.get_context("spawn")
    res_r = res_w = None
    pr = None
    try:
        res_r, res_w = ctx.Pipe(duplex=False)
        pr = ctx.Process(target=_vcheck_file_proc, args=(inp, tmp_path, res_w), daemon=True)
        ok, err = _start_proc_bounded(pr, deadline)
        if not ok:
            if res_r is not None:
                try:
                    res_r.close()
                except Exception:
                    pass
            return False, 0, f"dump_vcheck_start:{err}"
    except Exception as e:
        if res_r is not None:
            try:
                res_r.close()
            except Exception:
                pass
        return False, 0, f"dump_vcheck_setup:{type(e).__name__}: {e}"
    finally:
        if res_w is not None:
            try:
                res_w.close()
            except Exception:
                pass

    box = {}
    ev = threading.Event()

    def _recv():
        try:
            box["reply"] = res_r.recv()
        except BaseException as e:
            box["err"] = e
        finally:
            ev.set()

    try:
        try:
            threading.Thread(target=_recv, daemon=True).start()
        except Exception as e:
            return False, 0, f"dump_vcheck_thread:{type(e).__name__}: {e}"
        rem = max(0.0, deadline - time.monotonic())
        if not ev.wait(timeout=rem):
            return False, 0, "dump_vcheck_timeout"
        if "err" in box:
            return False, 0, f"dump_vcheck_ipc:{type(box['err']).__name__}: {box['err']}"
        if time.monotonic() > deadline:
            return False, 0, "dump_vcheck_overtime"
        return box["reply"]
    finally:
        if res_r is not None:
            try:
                res_r.close()
            except Exception:
                pass
        if pr is not None:
            try:
                if pr.is_alive():
                    pr.kill()
                pr.join(min(0.05, max(0.0, deadline - time.monotonic())))
            except Exception:
                pass


def _round_out_9(out):
    def fmt(x):
        return float(f"{x:.9f}")
    ps = []
    for p in out["placements"]:
        q = dict(p)
        if "vertices" in q:
            q["vertices"] = [[fmt(x), fmt(y)] for x, y in q["vertices"]]
        else:
            q["center"] = [fmt(c) for c in q["center"]]
        ps.append(q)
    return {"placements": ps}


def _ckpt_hmac(ckpt_key, payload_str):
    return hmac.new(ckpt_key.encode("utf-8"), payload_str.encode("utf-8"), hashlib.sha256).hexdigest()


def _read_verified_ckpt_payload(ckpt_path, ckpt_key=None):
    """Đọc & xác thực HMAC checkpoint đĩa cho cả `_disk_ckpt_n` và phục hồi ở tầng `solver.solve()` (H1).
    Trả `(n_sets_or_None, payload_str_or_None)`: `n_sets is None` biểu thị lỗi I/O/tài nguyên thoáng qua."""
    if not ckpt_path:
        return 0, None
    try:
        with open(ckpt_path, "rb") as cf:
            raw_b = cf.read()
    except FileNotFoundError:
        return 0, None
    except (OSError, MemoryError):
        return None, None
    try:
        if ckpt_key:
            if b"\n" not in raw_b:
                return 0, None
            mac_b, payload_b = raw_b.split(b"\n", 1)
            mac = mac_b.decode("ascii").strip()
            expected_mac = hmac.new(ckpt_key.encode("utf-8"), payload_b, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(mac, expected_mac):
                return 0, None
            payload_s = payload_b.decode("utf-8")
        else:
            payload_s = raw_b.decode("utf-8")
        d = json.loads(payload_s)
        ps = d.get("placements") if isinstance(d, dict) else None
        if not isinstance(ps, list) or not ps:
            return 0, None
        n_s = len({
            p.get("set_id") for p in ps
            if isinstance(p, dict) and isinstance(p.get("set_id"), (int, str)) and not isinstance(p.get("set_id"), bool)
        })
        return n_s, (payload_s if n_s > 0 else None)
    except MemoryError:
        return None, None
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return 0, None


def _disk_ckpt_n(ckpt_path, ckpt_key=None):
    """Mở trực tiếp checkpoint đĩa ở chế độ nhị phân (không gọi os.path.exists tránh nuốt lỗi I/O, H2):
    - Trả `0` nếu tệp chưa tồn tại (`FileNotFoundError`) hoặc nội dung hỏng/sai HMAC/lỗi giải mã UTF-8.
    - Trả `None` nếu gặp lỗi I/O/tài nguyên đọc khác (fail-safe: cấm ghi đè tệp checkpoint có thể tốt hơn)."""
    n_s, _ = _read_verified_ckpt_payload(ckpt_path, ckpt_key=ckpt_key)
    return n_s


def _validate_and_checkpoint(validator_mod, inp, spec, out, expected_n, min_ckpt_n, eff_ckpt, ckpt_key):
    """Kiểm định strict + tái kiểm định JSON làm tròn 9 chữ số + ghi checkpoint HMAC nguyên tử (dùng chung cho check & rescue)."""
    rep = validator_mod.check(inp, out, spec)
    valid = bool(rep["valid"])
    n_s = int(rep["n_strict"])
    verified_json = None
    ckpt_written_n = 0
    reval_err = None
    if valid and n_s == expected_n:
        last_exc = None
        for maker in (lambda: _round_out_9(out), lambda: out):
            try:
                raw_s = json.dumps(maker(), allow_nan=False)
                rep_s = validator_mod.check(inp, validator_mod.load_json_strict(raw_s), spec)
                if rep_s["valid"] and int(rep_s["n_strict"]) == n_s:
                    verified_json = raw_s
                    break
            except Exception as se:
                last_exc = se
                continue
        if verified_json is None:
            # Không ẩn lỗi tuần tự hóa/tái kiểm định (M1)
            reval_err = f"serialized_revalidation_failed:{type(last_exc).__name__ if last_exc else 'invalid'}"
        elif eff_ckpt:
            disk_n = _disk_ckpt_n(eff_ckpt, ckpt_key=ckpt_key)
            if disk_n is not None:
                floor_n = max(int(min_ckpt_n or 0), disk_n)
                if n_s > floor_n:
                    try:
                        body = f"{_ckpt_hmac(ckpt_key, verified_json)}\n{verified_json}" if ckpt_key else verified_json
                        ctmp = f"{eff_ckpt}.tmp{os.getpid()}"
                        with open(ctmp, "w", encoding="utf-8") as cf:
                            cf.write(body)
                        os.replace(ctmp, eff_ckpt)
                        ckpt_written_n = n_s
                    except Exception:
                        pass
    return valid, n_s, verified_json, ckpt_written_n, reval_err


def _validator_proc(inp, req_r, res_w, ckpt_path=None, ckpt_key=None):
    """Tiến trình cô lập (kill cứng được ở mức HĐH) phục vụ toàn bộ tiền xử lý (`validate_input`, `upper_bound`,
    oversized, MRR/Fraction), kiểm định strict (`check`), và nén cứu gần đạt (`rescue`).
    - Giao thức xuất bản checkpoint tự phục hồi (H1): ghi `<HMAC-SHA256(ckpt_key, payload)>\\n<payload>` nguyên tử
      lên đĩa bằng khóa bí mật `ckpt_key` của riêng lần chạy, nên ngay cả khi tiến trình bị kill trước khi kịp gửi
      phản hồi qua pipe, `solver.dump()` vẫn xác thực mật mã và khôi phục trọn vẹn checkpoint trên đĩa.
    - Nếu không tuần tự hóa/kiểm định lại được bản JSON của nghiệm hợp lệ (M1) -> báo lỗi `val_err` rõ ràng."""
    try:
        import validator
        spec = validator.validate_input(inp)
        ub_val = int(validator.upper_bound(spec))
        vert_counts = {
            pid: (4 if t["circle"] else len(t["verts"]))
            for pid, t in spec["types"].items()
        }
        res_w.send(("ready",))
        while True:
            try:
                req = req_r.recv()
            except EOFError:
                break
            if req is None:
                break
            op = req[0]
            if op == "warmup_slp":
                try:
                    import slp_rescue  # noqa: F401
                except Exception:
                    pass
                continue
            if op == "prep":
                _op, req_id, orient, sep, wall_reclaim, sym_dedup, compute_ub = req
                try:
                    if ub_val <= 0:
                        res_w.send(("prep", req_id, 0, False, None, None, None))
                        continue
                    oversized = _has_oversized_polygon(inp, sep=sep, wall_reclaim=wall_reclaim)
                    prepped = None if oversized else _prep_pieces(inp, orient, sep, wall_reclaim, sym_dedup=sym_dedup)
                    ub_est = None
                    if compute_ub and not oversized:
                        try:
                            ub_est = _ub_inflated_est(inp)
                        except Exception:
                            ub_est = None
                    res_w.send(("prep", req_id, ub_val, oversized, prepped, ub_est, None))
                except Exception as e:
                    res_w.send(("prep", req_id, ub_val, False, None, None, f"{type(e).__name__}: {e}"))
                continue

            if op == "check":
                _op, req_id, placed, anchor_origin, expected_n, min_ckpt_n, req_ckpt = req
                eff_ckpt = req_ckpt if req_ckpt is not None else ckpt_path
                try:
                    out = build_output(inp, placed, anchor_origin=anchor_origin)
                    valid, n_s, verified_json, ckpt_written_n, reval_err = _validate_and_checkpoint(
                        validator, inp, spec, out, expected_n, min_ckpt_n, eff_ckpt, ckpt_key,
                    )
                    if reval_err is not None:
                        res_w.send(("check", req_id, False, 0, None, None, 0, reval_err))
                    else:
                        res_w.send(("check", req_id, valid, n_s, out if valid else None, verified_json, ckpt_written_n, None))
                except Exception as e:
                    res_w.send(("check", req_id, False, 0, None, None, 0, f"{type(e).__name__}: {e}"))
                continue

            if op == "rescue":
                _op, req_id, placed, expected_n, min_ckpt_n, req_ckpt, rescue_deadline_abs, slp_max_margin, slp_cap_s, slp_cap_frac = req
                eff_ckpt = req_ckpt if req_ckpt is not None else ckpt_path
                try:
                    rdl_abs = float(rescue_deadline_abs)
                    if time.monotonic() >= rdl_abs:
                        res_w.send(("rescue", req_id, False, 0, None, None, 0, {"attempted": False, "rescued": False, "reason": "deadline_before_import"}, None))
                        continue
                    # Kiểm nhanh O(N) đúng đủ số lượng từng loại mảnh cho `expected_n` bộ trước khi chạy SLP/validator (LOW-R3-1: kiểm isinstance str)
                    cnt_chk = {}
                    bad_cnt = not isinstance(placed, (list, tuple)) or not placed or int(expected_n) <= 0
                    if not bad_cnt:
                        for it in placed:
                            if not (isinstance(it, (tuple, list)) and len(it) == 3 and isinstance(it[0], str) and it[0] in spec["types"]):
                                bad_cnt = True
                                break
                            cnt_chk[it[0]] = cnt_chk.get(it[0], 0) + 1
                    if bad_cnt or any(cnt_chk.get(pid, 0) != int(expected_n) * int(t["qty"]) for pid, t in spec["types"].items()):
                        res_w.send(("rescue", req_id, False, 0, None, None, 0, {"attempted": False, "rescued": False, "reason": "piece_count_mismatch"}, None))
                        continue
                    import slp_rescue
                    now_r = time.monotonic()
                    # HIGH-R2-2: không kẹp trần thấp 0,95s hay ép giảm `val_reserve` dưới chi phí kiểm định thật
                    n_v = sum(vert_counts.get(it[0], 4) for it in placed if isinstance(it, (tuple, list)) and it) if placed else 0
                    val_reserve = min(2.0, 0.18 + 0.0003 * (len(placed) if placed else 0) + 5e-6 * n_v)
                    slp_dl = rdl_abs - val_reserve
                    slp_avail = slp_dl - now_r
                    if slp_avail <= 0.02:
                        res_w.send(("rescue", req_id, False, 0, None, None, 0, {"attempted": False, "rescued": False, "reason": "no_budget_after_import"}, None))
                        continue
                    # HIGH-R3-2: khi có giai đoạn tiếp theo (`slp_cap_frac`), giới hạn mềm tính theo `slp_avail` THỰC TẾ
                    # (sau trừ `val_reserve` + import), nhường >= 75% `slp_avail` cho `near_clean` hoặc bỏ qua ngay nếu quá chật!
                    if slp_cap_frac is not None and math.isfinite(float(slp_cap_frac)) and 0.0 < float(slp_cap_frac) < 1.0:
                        if slp_avail < 0.45:
                            res_w.send(("rescue", req_id, False, 0, None, None, 0, {"attempted": False, "rescued": False, "reason": "skip_low_slp_avail"}, None))
                            continue
                        cap_lim = float(slp_cap_frac) * slp_avail
                        if slp_cap_s is not None and math.isfinite(float(slp_cap_s)) and float(slp_cap_s) > 0.0:
                            cap_lim = min(cap_lim, float(slp_cap_s))
                        slp_dl = min(slp_dl, now_r + max(0.03, cap_lim))
                    elif slp_cap_s is not None and math.isfinite(float(slp_cap_s)) and float(slp_cap_s) > 0.0:
                        slp_dl = min(slp_dl, now_r + float(slp_cap_s))
                    placed_r, r_diag = slp_rescue.rescue_near_miss(
                        inp, placed, slp_dl, max_margin=float(slp_max_margin),
                    )
                    if placed_r is None:
                        res_w.send(("rescue", req_id, False, 0, None, None, 0, r_diag, None))
                        continue
                    out = build_output(inp, placed_r, anchor_origin=True)
                    valid, n_s, verified_json, ckpt_written_n, reval_err = _validate_and_checkpoint(
                        validator, inp, spec, out, expected_n, min_ckpt_n, eff_ckpt, ckpt_key,
                    )
                    if reval_err is not None:
                        r_diag = dict(r_diag or {}, rescued=False, reason=reval_err)
                        res_w.send(("rescue", req_id, False, 0, None, None, 0, r_diag, reval_err))
                    else:
                        if not (valid and n_s == expected_n):
                            r_diag = dict(r_diag or {}, rescued=False, reason="validator_rejected")
                        res_w.send(("rescue", req_id, valid, n_s, out if valid else None, verified_json, ckpt_written_n, r_diag, None))
                except Exception as e:
                    err_diag = {"attempted": True, "rescued": False, "reason": f"exc:{type(e).__name__}"}
                    res_w.send(("rescue", req_id, False, 0, None, None, 0, err_diag, f"{type(e).__name__}: {e}"))
    except BaseException:
        pass
    finally:
        for c in (req_r, res_w):
            try:
                c.close()
            except Exception:
                pass


class _BoundedValidator:
    """Client tới tiến trình cô lập (tiền xử lý + kiểm định) với hạn cứng tuyệt đối: quá hạn là kill ngay."""

    def __init__(self, ctx, inp, ckpt_path=None, ckpt_key=None, init_ckpt_n=0):
        self._ctx = ctx
        self._inp = inp
        self._ckpt_path = ckpt_path
        self._ckpt_key = ckpt_key
        self._proc = None
        self._req_w = None
        self._res_r = None
        self._req_id = 0
        self._ready = False
        self._init_ckpt_n = max(0, int(init_ckpt_n or 0))
        self._ckpt_n = self._init_ckpt_n
        self._slp_warmed = False

    def reset_ckpt_floor(self, floor=None):
        """Dùng cho harness E21 khi tái sử dụng tiến trình kiểm định giữa các nhánh ở cùng `n_target` (L4: giữ `init_ckpt_n`)."""
        self._ckpt_n = self._init_ckpt_n if floor is None else max(0, int(floor))

    def warmup_slp(self):
        """Gửi lệnh nạp trước `slp_rescue` (scipy/HiGHS) phi-chặn trong lúc tiến trình con `sparrow` đang chạy."""
        if self._slp_warmed or self._proc is None or not self._proc.is_alive() or self._req_w is None:
            return
        try:
            self._req_w.send(("warmup_slp",))
            self._slp_warmed = True
        except Exception:
            pass

    def start(self, deadline=None):
        self.close(join_deadline=time.monotonic(), force_kill=True)
        req_r = req_w = res_r = res_w = None
        try:
            req_r, req_w = self._ctx.Pipe(duplex=False)
            res_r, res_w = self._ctx.Pipe(duplex=False)
            pr = self._ctx.Process(
                target=_validator_proc,
                args=(self._inp, req_r, res_w, self._ckpt_path, self._ckpt_key),
                daemon=True,
            )
            ok, _err = _start_proc_bounded(pr, deadline)
            if not ok:
                for c in (req_w, res_r):
                    try:
                        c.close()
                    except Exception:
                        pass
                return False
            self._proc = pr
            self._req_w = req_w
            self._res_r = res_r
            self._ready = False
            self._slp_warmed = False
            return True
        except Exception:
            for c in (req_w, res_r):
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass
            self._proc = None
            self._req_w = None
            self._res_r = None
            self._ready = False
            return False
        finally:
            for c in (req_r, res_w):
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass

    def ensure_ready(self, timeout=10.0):
        """Khởi động (nếu chưa sống) và chờ tín hiệu `('ready',)` trước khi bắt đầu tính giờ một lượt đo E21."""
        dl = time.monotonic() + float(timeout)
        if self._proc is None or not self._proc.is_alive():
            if not self.start(deadline=dl):
                return False
        if self._ready:
            return True
        res_r = self._res_r
        ev = threading.Event()
        ok_box = [False]

        def _wait_ready():
            try:
                msg = res_r.recv()
                if msg == ("ready",):
                    ok_box[0] = True
            except BaseException:
                pass
            finally:
                ev.set()

        try:
            threading.Thread(target=_wait_ready, daemon=True).start()
        except Exception:
            self.close(join_deadline=time.monotonic(), force_kill=True)
            return False
        rem = max(0.0, dl - time.monotonic())
        if not ev.wait(timeout=rem) or not ok_box[0]:
            self.close(join_deadline=time.monotonic(), force_kill=True)
            return False
        self._ready = True
        return True

    def _call(self, req_tuple, expected_op, rid, call_deadline, allow_respawn=True):
        now = time.monotonic()
        if now >= call_deadline:
            return "timeout", None, "deadline_expired"
        if self._proc is None or not self._proc.is_alive():
            if not allow_respawn:
                return "error", None, "worker_not_ready"
            if call_deadline - now < 0.2:
                return "timeout", None, "no_budget_to_spawn"
            if not self.start(deadline=call_deadline):
                return "error", None, "spawn_failed"
        req_w, res_r = self._req_w, self._res_r
        box = {}
        ev = threading.Event()

        def _rpc():
            try:
                req_w.send(req_tuple)
                while True:
                    reply = res_r.recv()
                    if reply == ("ready",):
                        self._ready = True
                        continue
                    if isinstance(reply, tuple) and len(reply) >= 2 and reply[0] == expected_op and reply[1] == rid:
                        box["reply"] = reply
                        break
            except BaseException as e:
                box["err"] = e
            finally:
                ev.set()

        try:
            threading.Thread(target=_rpc, daemon=True).start()
        except Exception as e:
            self.close(join_deadline=time.monotonic(), force_kill=True)
            return "error", None, f"thread:{type(e).__name__}: {e}"

        rem = max(0.0, call_deadline - time.monotonic())
        if not ev.wait(timeout=rem):
            self.close(join_deadline=time.monotonic(), force_kill=True)
            return "timeout", None, "hard_timeout"

        if "err" in box:
            err = box["err"]
            self.close(join_deadline=time.monotonic(), force_kill=True)
            return "error", None, f"rpc:{type(err).__name__}: {err}"

        return "ok", box["reply"], None

    def prep(self, orient, sep, wall_reclaim, sym_dedup, compute_ub, prep_deadline):
        """Tiền xử lý toàn diện (validate_input + upper_bound + oversized + MRR/Fraction + ub_est) có hạn cứng."""
        self._req_id += 1
        rid = self._req_id
        st, reply, err = self._call(
            ("prep", rid, orient, sep, wall_reclaim, sym_dedup, bool(compute_ub)),
            "prep", rid, prep_deadline, allow_respawn=True,
        )
        if st != "ok":
            return st, 0, False, None, None, err
        _op, _rid, ub_val, oversized, prepped, ub_est, perr = reply
        if time.monotonic() > prep_deadline:
            return "timeout", 0, False, None, None, "prep_overtime"
        if perr is not None:
            return "error", 0, False, None, None, perr
        return "ok", int(ub_val), bool(oversized), prepped, ub_est, None

    def check(self, placed, anchor_origin, val_deadline, expected_n, allow_respawn=True, ckpt_path=None):
        self._req_id += 1
        rid = self._req_id
        min_floor = 0 if ckpt_path is not None else int(self._ckpt_n)
        st, reply, err = self._call(
            ("check", rid, placed, anchor_origin, int(expected_n), min_floor, ckpt_path),
            "check", rid, val_deadline, allow_respawn=allow_respawn,
        )
        if st == "timeout":
            return "timeout", False, 0, None, None, f"val_{err}"
        if st != "ok":
            return "error", False, 0, None, None, f"val_{err}"
        _op, _rid, valid, n_strict, out, verified_json, ckpt_written_n, cerr = reply
        if ckpt_path is None and ckpt_written_n and ckpt_written_n > self._ckpt_n:
            self._ckpt_n = int(ckpt_written_n)
        if time.monotonic() > val_deadline:
            return "timeout", bool(valid), int(n_strict), None, verified_json, "val_overtime"
        if cerr is not None:
            return "val_err", False, 0, None, None, cerr
        return "ok", bool(valid), int(n_strict), out, verified_json, None

    def rescue(self, placed, rescue_deadline, expected_n, max_margin=45.0, allow_respawn=None, ckpt_path=None,
               slp_cap_s=None, slp_cap_frac=None):
        """Chạy Trans-SLP nén hậu xử lý trong tiến trình kiểm định cô lập có hạn cứng tuyệt đối `rescue_deadline`.
        `slp_cap_s`/`slp_cap_frac` (tùy chọn) giới hạn mềm vòng lặp SLP theo thời gian khả dụng thực (`slp_avail`)."""
        budget_s = max(0.0, float(rescue_deadline) - time.monotonic())
        if budget_s < 0.15:
            return "timeout", False, 0, None, None, {"attempted": False, "rescued": False, "reason": "no_budget"}, "rescue_no_budget"
        self._req_id += 1
        rid = self._req_id
        min_floor = 0 if ckpt_path is not None else int(self._ckpt_n)
        respawn = (budget_s >= 0.8) if allow_respawn is None else bool(allow_respawn)
        eff_margin = _safe_nonneg_float(max_margin, 45.0)
        eff_cap = _safe_nonneg_float(slp_cap_s, 0.0) if slp_cap_s is not None else None
        if eff_cap is not None and eff_cap <= 0.0:
            eff_cap = None
        eff_frac = _safe_nonneg_float(slp_cap_frac, 0.0) if slp_cap_frac is not None else None
        if eff_frac is not None and not (0.0 < eff_frac < 1.0):
            eff_frac = None
        st, reply, err = self._call(
            ("rescue", rid, placed, int(expected_n), min_floor, ckpt_path, float(rescue_deadline), float(eff_margin), eff_cap, eff_frac),
            "rescue", rid, rescue_deadline, allow_respawn=respawn,
        )
        if st == "timeout":
            return "timeout", False, 0, None, None, {"attempted": True, "rescued": False, "reason": f"rescue_{err}"}, f"rescue_{err}"
        if st != "ok":
            return "error", False, 0, None, None, {"attempted": True, "rescued": False, "reason": f"rescue_{err}"}, f"rescue_{err}"
        _op, _rid, valid, n_strict, out, verified_json, ckpt_written_n, r_diag, cerr = reply
        if ckpt_path is None and ckpt_written_n and ckpt_written_n > self._ckpt_n:
            self._ckpt_n = int(ckpt_written_n)
        if time.monotonic() > rescue_deadline:
            return "timeout", bool(valid), int(n_strict), None, verified_json, r_diag, "rescue_overtime"
        if cerr is not None:
            return "val_err", False, 0, None, None, r_diag, cerr
        return "ok", bool(valid), int(n_strict), out, verified_json, r_diag, None

    def close(self, join_deadline=None, force_kill=False):
        self._ready = False
        self._slp_warmed = False
        for c in (self._req_w, self._res_r):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
        self._req_w = None
        self._res_r = None
        pr = self._proc
        self._proc = None
        if pr is None:
            return
        try:
            if force_kill and pr.is_alive():
                pr.kill()
            elif pr.is_alive():
                rem = max(0.0, join_deadline - time.monotonic()) if join_deadline is not None else 0.15
                # Chỉ đợi thoát êm tối đa min(0.04s, 50% rem) để luôn dư thời gian cho kill + reap trong đúng hạn `join_deadline` (HIGH-2).
                if rem > 0.03:
                    pr.join(min(0.04, 0.5 * rem))
                if pr.is_alive():
                    pr.kill()
            if pr.is_alive():
                rem2 = max(0.0, join_deadline - time.monotonic()) if join_deadline is not None else 0.1
                pr.join(min(0.04, rem2))
        except Exception:
            pass


def _attempt_seed(base_seed, attempt_id, n_val, orient):
    """Hạt giống 32-bit chống đụng độ cho mỗi lượt thử của ladder (SHA-256 trên tuple đầy đủ)."""
    h = hashlib.sha256(f"{int(base_seed)}|{int(attempt_id)}|{int(n_val)}|{orient}".encode("utf-8")).digest()
    return int.from_bytes(h[:4], "big")


def _update_wmin(wmin, n, w_val, t_rel, wmin_raw=None):
    """Chỉ cập nhật wmin[n] theo min đơn điệu thực tế dùng float64 nguyên bản (không so sánh trên số đã làm tròn)."""
    if not math.isfinite(w_val):
        return
    if wmin_raw is not None:
        prev_raw = wmin_raw.get(n)
        if prev_raw is None or w_val < prev_raw:
            wmin_raw[n] = w_val
            wmin[n] = (round(w_val, 2), round(t_rel, 2))
        return
    prev = wmin.get(n)
    if prev is None or w_val < prev[0]:
        wmin[n] = (round(w_val, 2), round(t_rel, 2))


def _try_n(ctx, inp, spec, n, step_deadline, t0, workers, sep, seed, orient, opts, trace, wmin,
           attempts=None, hard_join_deadline=None, wmin_raw=None, strict_deadline=False, val_client=None,
           ckpt_path=None, verified_json_box=None, near_miss_box=None, on_w_update=None):
    """Chạy 1 tiến trình con sparrow cho đúng số bộ n tới step_deadline (đồng hồ monotonic).
    Kiểm định strict chạy qua `_BoundedValidator` cô lập có thể kill cứng đúng `val_cutoff`, bảo đảm
    KHÔNG bao giờ xuyên hạn cứng hay ăn vào ngân sách `reserve`.
    Trả (status, out_or_None, w_ok_or_None, err_msg_or_None);
    status ∈ {ACCEPTED, COMPLETED_MISS, DEADLINE, NATIVE_ERROR, SYSTEM_ERROR, IPC_ERROR, INVALID, SKIPPED}."""
    now = time.monotonic()
    opts_eff = dict(opts or {})
    finish_pad = float(opts_eff.get("finish_pad", 0.0))
    if step_deadline - now - finish_pad < 1.0:
        # M4: điền đầy đủ `decision_wall_s=0.0` và `teardown_s=0.0` cho nhánh skip sớm do hết ngân sách sau finish_pad
        att = dict(
            n=n, status=STATUS_SKIPPED, spawn_requested=round(now - t0, 3), configured_secs=0,
            rem_before_pad=round(step_deadline - now, 3), rem_before_pad_raw=float(step_deadline - now),
            decision_wall_s=0.0, teardown_s=0.0,
            kill_reason="insufficient_budget",
        )
        if attempts is not None:
            attempts.append(att)
        return STATUS_SKIPPED, None, None, None

    wall_reclaim = bool(opts_eff.get("wall_reclaim", True))
    t_try_start = time.monotonic()
    # Không tự tính `_prep_pieces` đồng bộ không giới hạn trên cha: nếu chưa có `_prepped` và không có `val_client`,
    # tiến trình con `_child` sẽ tự tính trong vùng thời gian bị giám sát bởi `step_deadline`.
    att = {
        "n": n,
        "orient": orient,
        "spawn_requested": round(t_try_start - t0, 3),
        "child_entered": None,
        "instance_ready": None,
        "solve_entry_intent_t": None,
        "solve_entered": None,
        "native_entry_intent_confirmed": False,
        "native_activity_confirmed": False,
        "native_solve_entered_confirmed": False,
        "first_expl_feas": None,
        "first_cmpr_feas": None,
        "solve_returned": None,
        "native_solve_s": None,
        "native_exposure_s": None,
        "native_exposure_to_feas_s": None,
        "time_to_last_feas_s": None,
        "native_exposure_child_s": None,
        "post_solve_emit_s": None,
        "emit_prep_s": None,
        "ipc_transfer_s": None,
        "feas_observed_t": None,
        "feas_emitted_t": None,
        "last_feas_emitted_t": None,
        "last_feas_received_raw": None,
        "decision_wall_s": None,
        "teardown_s": None,
        "native_completed": False,
        "native_solve_ok": False,
        "saw_final_event": False,
        "returned_sol_emitted": False,
        "treatment_phase_started": False,
        "rem_at_child_enter": None,
        "saw_unevaluated_feas": False,
        "had_validator_error": False,
        "parent_terminated": False,
        "spontaneous_exit": False,
        "pipe_drained": False,
        "drain_truncated": False,
        "pipe_clean_eof": False,
        "pipe_saw_ipc_err": False,
        "pipe_teardown_truncation": False,
        "val_timeout_unknown": False,
        "final_received": None,
        "child_reaped": None,
        "configured_secs": 0,
        "expl_secs": None,
        "cmpr_secs": None,
        "val_total_s": 0.0,
        "min_real_w": None,
        "min_real_w_raw": None,
        "min_real_w_all_raw": None,
        "native_min_w_raw": None,
        "n_w_suppressed": 0,
        "n_feas_events": 0,
        "n_invalid_rejected": 0,
        "n_validator_errors": 0,
        "late_valid": False,
        "exit_code": None,
        "kill_reason": None,
        "status": STATUS_DEADLINE,
    }

    # H3: cấp phát toàn bộ tài nguyên phía cha (local_q, biến trạng thái, hàm đóng, Pipe, Process) TRƯỚC khi khởi chạy
    # tiến trình con, để ngay khi `_start_proc_bounded` thành công thì đi thẳng vào `try ... finally` dọn sạch — không bao giờ mồ côi con!
    local_q = queue.Queue()
    reader_th = None
    reader_started = False
    status, best_out, best_w, err_msg = STATUS_DEADLINE, None, None, None
    # HIGH-3: tách biệt hoàn toàn 3 kênh ứng viên cứu (`near_clean`, `invalid_feas`, `uneval_feas`)
    # để 1 ứng viên `feas` lỗi nghiêm trọng (w <= L) KHÔNG BAO GIỜ ghi đè ứng viên `near` sạch (w > L)!
    best_near_clean = None
    best_invalid_feas = None
    best_uneval_feas = None
    saw_invalid = False
    saw_val_error = False
    saw_unevaluated_feas = False
    saw_final_feas = False
    t_first_prekill_ipc_main = None
    t_first_timeout_lock_main = None
    local_val = None
    # Ràng buộc cứng validation bởi chính `step_deadline` của bước hiện tại (không cho phép probe/jump 10s
    # tràn sang ngân sách toàn cục) đồng thời vẫn nằm dưới `hard_join_deadline - 0.05`.
    val_cutoff = step_deadline if strict_deadline else (min(step_deadline, hard_join_deadline - 0.05) if hard_join_deadline is not None else step_deadline)
    w_cutoff = step_deadline if strict_deadline else (min(step_deadline, hard_join_deadline) if hard_join_deadline is not None else step_deadline)
    end_cutoff = step_deadline if strict_deadline else (min(step_deadline, hard_join_deadline) if hard_join_deadline is not None else step_deadline)

    parent_conn = child_conn = None
    try:
        parent_conn, child_conn = ctx.Pipe(duplex=False)
        pr = ctx.Process(
            target=_child,
            args=(inp, n, step_deadline, t0, workers, sep, seed, child_conn, orient, opts_eff),
            daemon=True,
        )
    except Exception as e:
        for c in (parent_conn, child_conn):
            if c is not None:
                try:
                    c.close()
                except Exception:
                    pass
        att["status"] = STATUS_IPC_ERROR
        att["kill_reason"] = f"pipe_create:{type(e).__name__}"
        att["decision_wall_s"] = round(max(0.0, time.monotonic() - t_try_start), 3)
        att["teardown_s"] = 0.0
        if attempts is not None:
            attempts.append(att)
        return STATUS_IPC_ERROR, None, None, f"{type(e).__name__}: {e}"

    def _reader():
        try:
            while True:
                msg = parent_conn.recv()
                t_recv = time.monotonic()
                local_q.put(("msg", msg, t_recv))
                if isinstance(msg, tuple) and msg and msg[0] in ("end", "err", "skipped"):
                    local_q.put(("clean_end", None, t_recv))
                    break
        except EOFError as e:
            local_q.put(("eof", f"{type(e).__name__}: {e}", time.monotonic()))
        except (OSError, ValueError) as e:
            local_q.put(("ipc_err", f"{type(e).__name__}: {e}", time.monotonic()))
        except BaseException as e:
            local_q.put(("ipc_err", f"{type(e).__name__}: {e}", time.monotonic()))

    def _merge_meta(md):
        nonlocal saw_final_feas
        if not isinstance(md, dict):
            return
        if md.get("solve_entry_intent_t") is not None:
            if att["solve_entry_intent_t"] is None:
                att["solve_entry_intent_t"] = md["solve_entry_intent_t"]
            att["native_entry_intent_confirmed"] = True
        if md.get("native_solve_entered") is not None:
            # M4: không ghi đè mốc `solve_entered` pha 1 khi chế độ warm-start 2 pha cập nhật siêu dữ liệu pha 2
            if att["solve_entered"] is None:
                att["solve_entered"] = md["native_solve_entered"]
            att["native_solve_entered_confirmed"] = True
            att["native_entry_intent_confirmed"] = True
        if md.get("phase2_started"):
            # M2: pha 2 đã bắt đầu -> không giữ `native_solve_s` / `solve_returned` chỉ riêng pha 1 nếu pha 2 bị kill tại hạn
            att["solve_returned"] = None
            att["native_solve_s"] = None
            att["native_solve_ok"] = False
        for k in ("child_entered", "instance_ready", "solve_entered", "rem_before_pad", "rem_before_pad_raw",
                  "rem_at_child_enter", "rem_at_child_enter_raw",
                  "first_expl_feas", "first_cmpr_feas", "configured_secs", "expl_secs", "cmpr_secs"):
            if md.get(k) is not None and att.get(k) in (None, 0):
                att[k] = md[k]
        if md.get("treatment_phase_started"):
            att["treatment_phase_started"] = True
        if md.get("returned_sol_emitted"):
            att["returned_sol_emitted"] = True
        # Cho phép pha 2 cập nhật tổng `solve_returned` / `native_solve_s` / `native_solve_ok` mới nhất (M2/M3)
        for k in ("solve_returned", "native_solve_s", "native_solve_ok"):
            if md.get(k) is not None:
                att[k] = md[k]
        if md.get("n_feas") is not None:
            att["n_feas_events"] = max(att["n_feas_events"], int(md["n_feas"]))
        if md.get("n_w_suppressed") is not None:
            att["n_w_suppressed"] = max(att["n_w_suppressed"], int(md["n_w_suppressed"]))
        if md.get("native_min_w") is not None:
            nmw = float(md["native_min_w"])
            if math.isfinite(nmw) and (att["native_min_w_raw"] is None or nmw < att["native_min_w_raw"]):
                att["native_min_w_raw"] = nmw
        if md.get("is_final"):
            saw_final_feas = True

    def _record_w(w_val, t_recv):
        if not math.isfinite(w_val):
            return
        if att["min_real_w_all_raw"] is None or w_val < att["min_real_w_all_raw"]:
            att["min_real_w_all_raw"] = w_val
        # M1: đóng băng `min_real_w` tại thời điểm quyết định chấp nhận (`STATUS_ACCEPTED`), không để lượt xả
        # teardown cập nhật thêm độ rộng cải tiến phát sinh sau khi đã chấp nhận.
        if status != STATUS_ACCEPTED and t_recv <= w_cutoff:
            _update_wmin(wmin, n, w_val, t_recv - t0, wmin_raw=wmin_raw)
            if att["min_real_w_raw"] is None or w_val < att["min_real_w_raw"]:
                att["min_real_w_raw"] = w_val
                att["min_real_w"] = round(w_val, 2)
                if on_w_update is not None:
                    try:
                        on_w_update(n, w_val)
                    except Exception:
                        pass

    start_dl = min(step_deadline, hard_join_deadline) if hard_join_deadline is not None else step_deadline
    try:
        started_ok, start_err = _start_proc_bounded(pr, start_dl)
        if not started_ok:
            try:
                parent_conn.close()
            except Exception:
                pass
            # Quá hạn khởi động tiến trình là lỗi hạ tầng (STATUS_IPC_ERROR), KHÔNG đánh đồng với DEADLINE tìm kiếm (H1)
            att["status"] = STATUS_IPC_ERROR
            att["kill_reason"] = f"spawn_{start_err}"
            att["decision_wall_s"] = round(max(0.0, time.monotonic() - t_try_start), 3)
            att["teardown_s"] = 0.0
            if attempts is not None:
                attempts.append(att)
            return STATUS_IPC_ERROR, None, None, start_err
    finally:
        # Đóng ngay bản sao phía cha của đầu ghi để cha thấy EOF ngay nếu con chết
        try:
            child_conn.close()
        except Exception:
            pass

    try:
        try:
            reader_th = threading.Thread(target=_reader, daemon=True)
            reader_th.start()
            reader_started = True
        except Exception as e:
            status = STATUS_IPC_ERROR
            err_msg = f"reader_start:{type(e).__name__}: {e}"
            att["kill_reason"] = f"reader_start:{type(e).__name__}"
            return status, best_out, best_w, err_msg

        # C3.1: nếu tiến trình validator chưa khởi động (nhánh fast-prep in-process), khởi động bất đồng bộ NGAY SAU
        # khi tiến trình con `_child` đã chạy để 2 tiến trình nạp thư viện song song (~0s trễ khởi đầu so với C2).
        # Tôn trọng `strict_deadline=True` (MEDIUM-1: không tự respawn validator đã chết trong chế độ đo nghiêm ngặt).
        if (
            val_client is not None
            and not strict_deadline
            and (val_client._proc is None or not val_client._proc.is_alive())
            and (val_cutoff - time.monotonic()) >= 0.2
        ):
            val_client.start(deadline=min(val_cutoff, hard_join_deadline) if hard_join_deadline is not None else val_cutoff)

        # HIGH-2: KHÔNG gọi warmup_slp tại t=0 (sẽ chặn `val_client.check()` ~1,2s trên các bước chấp nhận nhanh).
        # Chỉ nạp trễ trong vòng lặp chính khi bước đã chạy >= 3s HOẶC nhận `near` đầu tiên và vẫn còn >= 4s trước hạn!
        warmed_this_step = False

        def _maybe_warmup_slp(force_now=False):
            nonlocal warmed_this_step
            if warmed_this_step or not opts_eff.get("slp_rescue") or val_client is None:
                return
            if _safe_nonneg_float(opts_eff.get("slp_max_s"), 1.8) <= 0.0:
                return
            now_w = time.monotonic()
            # LOW-4: đối chiếu trực tiếp với `val_cutoff` (nhỏ hơn hoặc bằng `step_deadline`)
            if (val_cutoff - now_w) < 4.0:
                return
            if force_now or (now_w - t_try_start) >= 3.0:
                val_client.warmup_slp()
                warmed_this_step = True

        while time.monotonic() < step_deadline:
            rem_wait = step_deadline - time.monotonic()
            if rem_wait <= 0.0:
                break
            try:
                ev_kind, payload, t_recv = local_q.get(timeout=min(0.25, rem_wait))
            except queue.Empty:
                _maybe_warmup_slp(force_now=False)
                if not pr.is_alive() and not reader_th.is_alive():
                    status = STATUS_IPC_ERROR
                    att["kill_reason"] = "child_exited_silently"
                    break
                continue

            if ev_kind == "clean_end":
                continue
            if ev_kind in ("eof", "ipc_err"):
                if ev_kind == "ipc_err":
                    att["pipe_saw_ipc_err"] = True
                    if t_first_prekill_ipc_main is None or t_recv < t_first_prekill_ipc_main:
                        t_first_prekill_ipc_main = t_recv
                if status == STATUS_DEADLINE:
                    status = STATUS_IPC_ERROR
                    err_msg = str(payload)
                    att["kill_reason"] = "pipe_eof" if ev_kind == "eof" else "pipe_ipc_err"
                break

            if not (isinstance(payload, tuple) and len(payload) >= 4):
                continue
            kind = payload[0]
            t_rel = t_recv - t0

            if kind == "meta":
                _merge_meta(payload[3])
                continue
            if kind == "skipped":
                _merge_meta(payload[3])
                # M2: áp dụng đồng nhất biên `t_recv <= end_cutoff` giữa vòng nhận chính và 2 vòng xả sau hạn
                if t_recv <= end_cutoff:
                    status = STATUS_SKIPPED
                    att["kill_reason"] = "child_skipped"
                else:
                    att["kill_reason"] = "deadline_late_skipped"
                break
            if kind == "prog":
                _merge_meta(payload[3])
                _record_w(float(payload[2]), t_recv)
                _maybe_warmup_slp(force_now=False)
                continue
            if kind == "near":
                w_near = float(payload[2])
                placed_near = payload[3]
                if len(payload) >= 5 and isinstance(payload[4], dict):
                    _merge_meta(payload[4])
                _record_w(w_near, t_recv)
                if math.isfinite(w_near) and placed_near and (best_near_clean is None or w_near < best_near_clean[0]):
                    best_near_clean = (w_near, placed_near)
                _maybe_warmup_slp(force_now=True)
                continue
            if kind == "err":
                err_status = payload[2] if len(payload) >= 5 else STATUS_SYSTEM_ERROR
                err_msg_d = str(payload[3] if len(payload) >= 5 else payload[2])
                if len(payload) >= 5:
                    _merge_meta(payload[4])
                if t_recv <= end_cutoff:
                    err_msg = err_msg_d
                    trace.append((n, round(t_rel, 1), None, f"err:{err_msg[:80]}"))
                    norm_err = err_status if err_status in (STATUS_NATIVE_ERROR, STATUS_SYSTEM_ERROR, STATUS_IPC_ERROR) else STATUS_SYSTEM_ERROR
                    # H3: lỗi validator chưa được giải quyết ưu tiên cao hơn lỗi góc có thể hồi phục (`STATUS_NATIVE_ERROR`)
                    status = STATUS_VAL_ERROR if (saw_val_error and norm_err == STATUS_NATIVE_ERROR) else norm_err
                    att["kill_reason"] = "child_error"
                else:
                    att["post_timeout_err"] = err_msg_d
                    att["kill_reason"] = "deadline_late_err"
                break
            if kind == "feas":
                # Kiểm tra từng ứng viên theo đúng thứ tự FIFO qua tiến trình `_BoundedValidator` có hạn cứng val_cutoff.
                w_val = float(payload[2])
                placed = payload[3]
                feas_md = payload[4] if len(payload) >= 5 and isinstance(payload[4], dict) else {}
                if feas_md:
                    _merge_meta(feas_md)
                _record_w(w_val, t_recv)
                # M3/M4: tách riêng mốc ứng viên gần nhất (`last_feas_*`) khỏi mốc ứng viên ĐƯỢC CHẤP NHẬN
                # (`feas_received_raw`/`feas_emitted_t`, chỉ đóng băng cho `STATUS_ACCEPTED` hoặc `late_valid`).
                att["last_feas_received_raw"] = t_rel
                if feas_md.get("feas_emitted_t") is not None:
                    att["last_feas_emitted_t"] = feas_md.get("feas_emitted_t")
                now_guard = time.monotonic()
                if now_guard >= step_deadline or now_guard >= val_cutoff:
                    saw_unevaluated_feas = True
                    if near_miss_box is not None and math.isfinite(w_val) and placed and (best_uneval_feas is None or w_val < best_uneval_feas[0]):
                        best_uneval_feas = (w_val, placed)
                    # M1: ghi nhận mốc timeout thực tế (`now_guard`), không lùi về mốc nhận ứng viên `t_recv`
                    if t_first_timeout_lock_main is None or now_guard < t_first_timeout_lock_main:
                        t_first_timeout_lock_main = now_guard
                    att["kill_reason"] = "deadline_val_guard"
                    break
                vc = val_client
                if vc is None:
                    if local_val is None:
                        local_val = _BoundedValidator(ctx, inp)
                    vc = local_val
                t_val_start = time.monotonic()
                v_st, v_valid, v_n, v_out, v_json, v_err = vc.check(
                    placed, wall_reclaim, val_cutoff, expected_n=n,
                    allow_respawn=(val_client is None or not strict_deadline), ckpt_path=ckpt_path,
                )
                t_after_val = time.monotonic()
                att["val_total_s"] = round(att["val_total_s"] + (t_after_val - t_val_start), 4)
                t_val_done = t_after_val - t0
                if v_st == "timeout":
                    saw_unevaluated_feas = True
                    # M1: ghi nhận mốc timeout thực tế (`t_after_val`), không lùi về `t_recv` để không che lỗi IPC xảy ra trước lúc hết giờ
                    if t_first_timeout_lock_main is None or t_after_val < t_first_timeout_lock_main:
                        t_first_timeout_lock_main = t_after_val
                    if v_valid and v_n == n:
                        att["late_valid"] = True
                        att["feas_received_raw"] = t_rel
                        att["feas_observed_t"] = feas_md.get("feas_observed_t")
                        att["feas_emitted_t"] = feas_md.get("feas_emitted_t")
                        att["val_s"] = round(t_after_val - t_val_start, 4)
                        att["final_received"] = round(t_val_done, 3)
                        att["final_received_raw"] = t_val_done
                        att["kill_reason"] = "val_overtime"
                        if verified_json_box is not None and v_json is not None and n > int(verified_json_box.get("n", 0)):
                            verified_json_box["n"] = n
                            verified_json_box["json"] = v_json
                    else:
                        att["val_timeout_unknown"] = True
                        att["kill_reason"] = str(v_err or "val_hard_timeout")
                        if near_miss_box is not None and math.isfinite(w_val) and placed and (best_uneval_feas is None or w_val < best_uneval_feas[0]):
                            best_uneval_feas = (w_val, placed)
                    break
                if v_st == "error":
                    # H3: sập tiến trình kiểm định SAU khi nhận ứng viên là lỗi kiểm định phụ thuộc ứng viên
                    # (`STATUS_VAL_ERROR`), không phân loại thành lỗi hạ tầng độc lập (`STATUS_IPC_ERROR`) để
                    # tránh ưu ái/retry riêng cho nhánh sinh hình học bệnh lý.
                    saw_val_error = True
                    status = STATUS_VAL_ERROR
                    err_msg = str(v_err)
                    att["had_validator_error"] = True
                    att["n_validator_errors"] += 1
                    att["kill_reason"] = "val_worker_error"
                    break
                if v_st == "val_err":
                    saw_val_error = True
                    att["had_validator_error"] = True
                    att["n_validator_errors"] += 1
                    trace.append((n, round(t_val_done, 1), round(w_val, 1), f"val_err:{str(v_err)[:40]}"))
                    continue
                trace.append((n, round(t_val_done, 1), round(w_val, 1), v_n))
                # M1: kiểm tra `t_after_val <= val_cutoff` đồng nhất với validator trước khi gán `STATUS_ACCEPTED`
                # để loại bỏ cửa sổ trễ lập lịch giữa validator và tiến trình cha ở cả production lẫn replay.
                if t_after_val > val_cutoff:
                    if v_valid and v_n == n:
                        saw_unevaluated_feas = True
                        if t_first_timeout_lock_main is None or t_after_val < t_first_timeout_lock_main:
                            t_first_timeout_lock_main = t_after_val
                        att["late_valid"] = True
                        att["feas_received_raw"] = t_rel
                        att["feas_observed_t"] = feas_md.get("feas_observed_t")
                        att["feas_emitted_t"] = feas_md.get("feas_emitted_t")
                        att["val_s"] = round(t_after_val - t_val_start, 4)
                        att["final_received"] = round(t_val_done, 3)
                        att["final_received_raw"] = t_val_done
                        att["kill_reason"] = "val_overtime"
                        if verified_json_box is not None and v_json is not None and n > int(verified_json_box.get("n", 0)):
                            verified_json_box["n"] = n
                            verified_json_box["json"] = v_json
                    else:
                        saw_invalid = True
                        att["n_invalid_rejected"] += 1
                        att["kill_reason"] = "deadline"
                    break
                if v_valid and v_n == n:
                    status, best_out, best_w = STATUS_ACCEPTED, v_out, w_val
                    if verified_json_box is not None and v_json is not None and n >= int(verified_json_box.get("n", 0)):
                        verified_json_box["n"] = n
                        verified_json_box["json"] = v_json
                    att["feas_received_raw"] = t_rel
                    att["feas_observed_t"] = feas_md.get("feas_observed_t")
                    att["feas_emitted_t"] = feas_md.get("feas_emitted_t")
                    att["val_s"] = round(t_after_val - t_val_start, 4)
                    att["final_received"] = round(t_val_done, 3)
                    att["final_received_raw"] = t_val_done
                    att["kill_reason"] = "accepted"
                    break
                saw_invalid = True
                att["n_invalid_rejected"] += 1
                if near_miss_box is not None and math.isfinite(w_val) and placed and (best_invalid_feas is None or w_val < best_invalid_feas[0]):
                    best_invalid_feas = (w_val, placed)
                continue
            if kind == "end":
                w_val = float(payload[2])
                _merge_meta(payload[3])
                _record_w(w_val, t_recv)
                if t_recv > end_cutoff:
                    att["kill_reason"] = "deadline_late_end"
                    break
                att["final_received"] = round(t_rel, 3)
                att["final_received_raw"] = t_rel
                trace.append((n, round(t_rel, 1), round(w_val, 1), "end"))
                status = STATUS_VAL_ERROR if saw_val_error else (STATUS_INVALID if saw_invalid else STATUS_COMPLETED_MISS)
                att["kill_reason"] = "completed"
                break
        else:
            att["kill_reason"] = "deadline"

        # Xả nhanh phi-chặn các bản tin siêu nhẹ đã có sẵn trong local_q; KHÔNG chạy validator sau hạn,
        # và áp dụng CÙNG quy tắc ưu tiên khóa timeout (`_is_timeout_locked`) ở cả 2 vòng xả để không ghi đè
        # `val_overtime` / `val_timeout_unknown` / `deadline_val_guard` bằng `err`/`eof`/`ipc_err`/`skipped` (H1).
        def _is_timeout_locked():
            return (
                bool(att["late_valid"])
                or bool(att["val_timeout_unknown"])
                or bool(saw_unevaluated_feas)
                or att.get("kill_reason") in ("val_overtime", "val_timeout", "deadline_val_guard", "deadline_unevaluated_feas")
            )

        # H2: xả nhanh có hạn cứng tổng thời gian & trần số bản tin (20ms / 256 tin) trước khi kill producer
        pre_drain_dl = min(
            time.monotonic() + 0.02,
            (hard_join_deadline - 0.15) if hard_join_deadline is not None else (time.monotonic() + 0.02),
        )
        pre_drained = 0
        while status == STATUS_DEADLINE and pre_drained < 256 and time.monotonic() < pre_drain_dl:
            try:
                ev_kind, payload, t_recv = local_q.get_nowait()
            except queue.Empty:
                break
            pre_drained += 1
            t_rel = t_recv - t0
            if ev_kind == "clean_end":
                continue
            if ev_kind in ("eof", "ipc_err"):
                if ev_kind == "ipc_err":
                    att["pipe_saw_ipc_err"] = True
                    if t_first_prekill_ipc_main is None or t_recv < t_first_prekill_ipc_main:
                        t_first_prekill_ipc_main = t_recv
                if not _is_timeout_locked():
                    status = STATUS_IPC_ERROR
                    err_msg = str(payload)
                    att["kill_reason"] = "pipe_eof" if ev_kind == "eof" else "pipe_ipc_err"
                break
            if not (isinstance(payload, tuple) and len(payload) >= 4):
                continue
            kind = payload[0]
            if kind == "meta":
                _merge_meta(payload[3])
            elif kind == "prog":
                _merge_meta(payload[3])
                _record_w(float(payload[2]), t_recv)
            elif kind == "near":
                w_near = float(payload[2])
                placed_near = payload[3]
                if len(payload) >= 5 and isinstance(payload[4], dict):
                    _merge_meta(payload[4])
                _record_w(w_near, t_recv)
                if math.isfinite(w_near) and placed_near and (best_near_clean is None or w_near < best_near_clean[0]):
                    best_near_clean = (w_near, placed_near)
            elif kind == "feas":
                if len(payload) >= 5 and isinstance(payload[4], dict):
                    _merge_meta(payload[4])
                    if payload[4].get("feas_emitted_t") is not None:
                        att["last_feas_emitted_t"] = payload[4].get("feas_emitted_t")
                att["last_feas_received_raw"] = t_rel
                w_f_pre = float(payload[2])
                _record_w(w_f_pre, t_recv)
                if near_miss_box is not None and math.isfinite(w_f_pre) and payload[3] and (best_uneval_feas is None or w_f_pre < best_uneval_feas[0]):
                    best_uneval_feas = (w_f_pre, payload[3])
                # M1/M2: đồng bộ điều kiện `t_recv <= step_deadline` giữa cả 2 vòng xả; mốc khóa timeout là `step_deadline`
                if t_recv <= step_deadline:
                    saw_unevaluated_feas = True
                    if t_first_timeout_lock_main is None or step_deadline < t_first_timeout_lock_main:
                        t_first_timeout_lock_main = step_deadline
            elif kind == "end":
                w_val = float(payload[2])
                _merge_meta(payload[3])
                _record_w(w_val, t_recv)
                trace.append((n, round(t_rel, 1), round(w_val, 1), "end"))
                if not att["late_valid"]:
                    att["final_received"] = round(t_rel, 3)
                    att["final_received_raw"] = t_rel
                if att["late_valid"]:
                    status = STATUS_DEADLINE
                    att["kill_reason"] = "val_overtime"
                elif saw_unevaluated_feas:
                    status = STATUS_DEADLINE
                    if att["kill_reason"] == "deadline":
                        att["kill_reason"] = "deadline_unevaluated_feas"
                elif _is_timeout_locked():
                    status = STATUS_DEADLINE
                elif t_recv > end_cutoff:
                    status = STATUS_DEADLINE
                    att["kill_reason"] = "deadline_late_end"
                else:
                    status = STATUS_VAL_ERROR if saw_val_error else (STATUS_INVALID if saw_invalid else STATUS_COMPLETED_MISS)
                    att["kill_reason"] = "completed"
                break
            elif kind == "err":
                err_status = payload[2] if len(payload) >= 5 else STATUS_SYSTEM_ERROR
                err_msg_d = str(payload[3] if len(payload) >= 5 else payload[2])
                if len(payload) >= 5:
                    _merge_meta(payload[4])
                if (not _is_timeout_locked()) and t_recv <= end_cutoff:
                    err_msg = err_msg_d
                    trace.append((n, round(t_rel, 1), None, f"err:{err_msg[:80]}"))
                    norm_err = err_status if err_status in (STATUS_NATIVE_ERROR, STATUS_SYSTEM_ERROR, STATUS_IPC_ERROR) else STATUS_SYSTEM_ERROR
                    status = STATUS_VAL_ERROR if (saw_val_error and norm_err == STATUS_NATIVE_ERROR) else norm_err
                    att["kill_reason"] = "child_error"
                else:
                    att["post_timeout_err"] = err_msg_d
                break
            elif kind == "skipped":
                _merge_meta(payload[3])
                if (not _is_timeout_locked()) and t_recv <= end_cutoff:
                    status = STATUS_SKIPPED
                    att["kill_reason"] = "child_skipped"
                break
    finally:
        decision_end = time.monotonic()
        att["decision_wall_s"] = round(max(0.0, decision_end - t_try_start), 3)
        # Chỉ đánh dấu tự phát khi con tự đóng EOF / thoát im lặng TRƯỚC khi cha ngắt (M1)
        spontaneous_pipe_break = (
            status == STATUS_IPC_ERROR
            and att.get("kill_reason") in ("pipe_eof", "child_exited_silently")
        )
        # Nếu con vừa tự đóng pipe (`pipe_eof`), chờ tối đa 0,1s để kernel hoàn tất cập nhật exitcode
        # TRƯỚC khi gọi `pr.kill()` (tránh race Windows đóng handle pipe trước khi kernel chốt mã thoát 139).
        if spontaneous_pipe_break and pr.exitcode is None:
            j_eof = min(0.1, max(0.0, hard_join_deadline - time.monotonic())) if hard_join_deadline is not None else 0.1
            if j_eof > 0.0:
                try:
                    pr.join(j_eof)
                except Exception:
                    pass
        pre_kill_exit = pr.exitcode
        parent_killed = False
        if pre_kill_exit is None and pr.is_alive():
            if att["kill_reason"] is None:
                att["kill_reason"] = "deadline"
            try:
                pr.kill()
                parent_killed = True
            except OSError:
                pass
        att["parent_terminated"] = parent_killed
        if hard_join_deadline is not None:
            join_lim = min(0.5, max(0.0, hard_join_deadline - time.monotonic()))
        else:
            join_lim = 0.5
        try:
            pr.join(join_lim)
        except Exception:
            pass
        att["exit_code"] = pr.exitcode
        if pr.exitcode is not None:
            att["child_reaped"] = round(time.monotonic() - t0, 3)
        # Nếu con đã tự thoát với mã khác 0 TRƯỚC khi cha gọi kill() ở trạng thái DEADLINE/IPC_ERROR -> đánh dấu CHILD_CRASH,
        # NHƯNG luôn tôn trọng khóa ưu tiên timeout (`val_overtime` / `val_timeout_unknown` / `deadline_val_guard`, M1).
        timeout_locked_pre = (
            bool(att["late_valid"])
            or bool(att["val_timeout_unknown"])
            or bool(saw_unevaluated_feas)
            or att.get("kill_reason") in ("val_overtime", "val_timeout", "deadline_val_guard", "deadline_unevaluated_feas")
        )
        spontaneous_pre_kill_crash = (
            not parent_killed
            and pre_kill_exit not in (None, 0)
            and status in (STATUS_DEADLINE, STATUS_IPC_ERROR)
        )
        # M3: chỉ nâng cấp thành `CHILD_CRASH` khi con THỰC SỰ tự thoát với mã khác 0 (`not parent_killed` và `exitcode not in (None, 0)`),
        # không bao giờ gán nhầm `CHILD_CRASH` khi con thoát mã 0 bình thường hoặc bị cha kill!
        if timeout_locked_pre and spontaneous_pre_kill_crash:
            att["post_timeout_exit_code"] = pre_kill_exit
        elif spontaneous_pre_kill_crash or (
            status == STATUS_IPC_ERROR and (not parent_killed) and pr.exitcode not in (None, 0)
        ):
            status = STATUS_CHILD_CRASH
            att["spontaneous_exit"] = True
            att["kill_reason"] = f"child_crash_rc_{pr.exitcode}"
        # Đồng bộ hóa luồng đọc TRƯỚC khi đóng parent_conn: sau khi tiến trình con đã thoát, OS tự đóng đầu ghi pipe
        # nên `_reader()` xả nốt mọi thông điệp đã đệm trong kernel rồi thoát EOF trong vài ms.
        pipe_saw_terminal_msg = False
        pipe_saw_eof = False
        pipe_saw_prekill_ipc_err = bool(att.get("pipe_saw_ipc_err", False))
        pipe_saw_postkill_ipc_err = False
        # M2: bảo toàn dấu thời gian monotonic thực tế của lỗi IPC và khóa timeout (không dựng giả `decision_end - 1e-6`)
        t_first_prekill_ipc = t_first_prekill_ipc_main
        t_first_timeout_lock = t_first_timeout_lock_main

        fin_drain_dl = hard_join_deadline if hard_join_deadline is not None else (decision_end + 0.35)

        def _drain_final_queue():
            nonlocal status, err_msg, saw_unevaluated_feas, best_near_clean, best_uneval_feas
            nonlocal pipe_saw_terminal_msg, pipe_saw_eof, pipe_saw_prekill_ipc_err, pipe_saw_postkill_ipc_err
            nonlocal t_first_prekill_ipc, t_first_timeout_lock
            timeout_locked = (t_first_timeout_lock is not None)
            n_fin_drained = 0
            hit_empty = False
            # H2: áp dụng hạn cứng teardown dùng chung & trần 512 bản tin để chặn tuyệt đối backlog vô hạn
            while n_fin_drained < 512 and time.monotonic() < fin_drain_dl:
                try:
                    ev_kind, payload, t_recv = local_q.get_nowait()
                except queue.Empty:
                    hit_empty = True
                    break
                n_fin_drained += 1
                if ev_kind == "clean_end":
                    pipe_saw_terminal_msg = True
                    continue
                if ev_kind == "eof":
                    pipe_saw_eof = True
                    continue
                if ev_kind == "ipc_err":
                    if parent_killed and t_recv >= decision_end:
                        pipe_saw_postkill_ipc_err = True
                    else:
                        pipe_saw_prekill_ipc_err = True
                        if t_first_prekill_ipc is None or t_recv < t_first_prekill_ipc:
                            t_first_prekill_ipc = t_recv
                    continue
                if ev_kind != "msg" or not (isinstance(payload, tuple) and len(payload) >= 4):
                    continue
                dkind = payload[0]
                t_rel_d = t_recv - t0
                if dkind == "meta":
                    _merge_meta(payload[3])
                elif dkind == "prog":
                    _merge_meta(payload[3])
                    _record_w(float(payload[2]), t_recv)
                elif dkind == "near":
                    w_near = float(payload[2])
                    placed_near = payload[3]
                    if len(payload) >= 5 and isinstance(payload[4], dict):
                        _merge_meta(payload[4])
                    _record_w(w_near, t_recv)
                    if status != STATUS_ACCEPTED and math.isfinite(w_near) and placed_near and (best_near_clean is None or w_near < best_near_clean[0]):
                        best_near_clean = (w_near, placed_near)
                elif dkind == "feas":
                    if len(payload) >= 5 and isinstance(payload[4], dict):
                        _merge_meta(payload[4])
                        if payload[4].get("feas_emitted_t") is not None:
                            att["last_feas_emitted_t"] = payload[4].get("feas_emitted_t")
                    att["last_feas_received_raw"] = t_rel_d
                    w_f_fin = float(payload[2])
                    _record_w(w_f_fin, t_recv)
                    if status != STATUS_ACCEPTED and near_miss_box is not None and math.isfinite(w_f_fin) and payload[3] and (best_uneval_feas is None or w_f_fin < best_uneval_feas[0]):
                        best_uneval_feas = (w_f_fin, payload[3])
                    # M1: chỉ khóa ưu tiên timeout cho ứng viên nhận TRƯỚC hạn (`t_recv <= step_deadline`)
                    # để bản tin trễ sau hạn không che lấp lỗi IPC xảy ra trước hạn theo thứ tự thời gian!
                    if status != STATUS_ACCEPTED and t_recv <= step_deadline:
                        saw_unevaluated_feas = True
                        timeout_locked = True
                        if t_first_timeout_lock is None or step_deadline < t_first_timeout_lock:
                            t_first_timeout_lock = step_deadline
                        if status == STATUS_DEADLINE and att["kill_reason"] == "deadline":
                            att["kill_reason"] = "deadline_unevaluated_feas"
                elif dkind == "end":
                    pipe_saw_terminal_msg = True
                    w_val_d = float(payload[2])
                    _merge_meta(payload[3])
                    _record_w(w_val_d, t_recv)
                    if status == STATUS_DEADLINE:
                        if not att["late_valid"]:
                            att["final_received"] = round(t_rel_d, 3)
                            att["final_received_raw"] = t_rel_d
                        if att["late_valid"]:
                            att["kill_reason"] = "val_overtime"
                        elif saw_unevaluated_feas:
                            if att["kill_reason"] == "deadline":
                                att["kill_reason"] = "deadline_unevaluated_feas"
                        elif (not timeout_locked) and t_recv <= end_cutoff:
                            status = STATUS_VAL_ERROR if saw_val_error else (STATUS_INVALID if saw_invalid else STATUS_COMPLETED_MISS)
                            att["kill_reason"] = "completed"
                elif dkind == "err":
                    pipe_saw_terminal_msg = True
                    err_st_d = payload[2] if len(payload) >= 5 else STATUS_SYSTEM_ERROR
                    err_msg_d = str(payload[3] if len(payload) >= 5 else payload[2])
                    if len(payload) >= 5:
                        _merge_meta(payload[4])
                    # M2: bản tin `err` báo `STATUS_IPC_ERROR` từ con luôn phải ghi nhận cờ lỗi IPC kể cả sau `ACCEPTED`
                    if err_st_d == STATUS_IPC_ERROR:
                        if parent_killed and t_recv >= decision_end:
                            pipe_saw_postkill_ipc_err = True
                        else:
                            pipe_saw_prekill_ipc_err = True
                            if t_first_prekill_ipc is None or t_recv < t_first_prekill_ipc:
                                t_first_prekill_ipc = t_recv
                    if status == STATUS_DEADLINE:
                        if (not timeout_locked) and t_recv <= end_cutoff:
                            err_msg = err_msg_d
                            norm_err = err_st_d if err_st_d in (STATUS_NATIVE_ERROR, STATUS_SYSTEM_ERROR, STATUS_IPC_ERROR) else STATUS_SYSTEM_ERROR
                            status = STATUS_VAL_ERROR if (saw_val_error and norm_err == STATUS_NATIVE_ERROR) else norm_err
                            att["kill_reason"] = "child_error"
                        else:
                            att["post_timeout_err"] = err_msg_d
                elif dkind == "skipped":
                    pipe_saw_terminal_msg = True
                    _merge_meta(payload[3])
                    if status == STATUS_DEADLINE and (not timeout_locked) and t_recv <= end_cutoff:
                        status = STATUS_SKIPPED
                        att["kill_reason"] = "child_skipped"
            return (not hit_empty) and (not local_q.empty())

        if reader_started and reader_th is not None:
            r_lim = min(0.2, max(0.0, hard_join_deadline - time.monotonic())) if hard_join_deadline is not None else 0.2
            if r_lim > 0.0 and pr.exitcode is not None:
                try:
                    reader_th.join(r_lim)
                except RuntimeError:
                    pass
            _drain_final_queue()
        try:
            parent_conn.close()
        except Exception:
            pass
        if reader_started and reader_th is not None:
            if reader_th.is_alive():
                r_lim2 = min(0.05, max(0.0, hard_join_deadline - time.monotonic())) if hard_join_deadline is not None else 0.05
                if r_lim2 > 0.0:
                    try:
                        reader_th.join(r_lim2)
                    except RuntimeError:
                        pass
            # H2: xả nốt mọi thông điệp cuối có thể vừa vào `local_q` trong lượt join thứ hai và kiểm tra cạn thực sự
            fin_trunc = _drain_final_queue()
            reader_done = not reader_th.is_alive()
            q_empty = local_q.empty()
            att["drain_truncated"] = bool(fin_trunc or not q_empty)
            att["pipe_drained"] = bool(reader_done and q_empty and not att["drain_truncated"])
            att["pipe_saw_ipc_err"] = bool(pipe_saw_prekill_ipc_err)
            att["pipe_teardown_truncation"] = bool(pipe_saw_postkill_ipc_err and not pipe_saw_prekill_ipc_err)
            timeout_locked_fin = (t_first_timeout_lock is not None)
            ipc_precedes_timeout = (
                pipe_saw_prekill_ipc_err
                and (not timeout_locked_fin or (t_first_prekill_ipc is not None and t_first_prekill_ipc < t_first_timeout_lock))
            )
            if status == STATUS_DEADLINE and ipc_precedes_timeout:
                # M1: theo đúng thứ tự thời gian — lỗi IPC xảy ra trước mốc khóa timeout vẫn nâng cấp thành IPC_ERROR
                status = STATUS_IPC_ERROR
                att["kill_reason"] = "pipe_ipc_err_drain"
            elif status == STATUS_DEADLINE and pipe_saw_postkill_ipc_err:
                if att["kill_reason"] == "deadline":
                    att["kill_reason"] = "deadline_teardown_truncation"
            elif (
                status == STATUS_DEADLINE
                and (not parent_killed)
                and pipe_saw_eof
                and (not pipe_saw_terminal_msg)
                and (not timeout_locked_fin)
                and pr.exitcode not in (None, 0)
            ):
                # M1: chỉ gán CHILD_CRASH khi mã thoát thực sự khác 0 (đồng nhất với quy tắc trước vòng xả)
                status = STATUS_CHILD_CRASH
                att["spontaneous_exit"] = True
                att["kill_reason"] = f"spontaneous_eof_rc_{pr.exitcode}"
            att["pipe_clean_eof"] = bool(
                att["pipe_drained"]
                and not pipe_saw_prekill_ipc_err
                and not pipe_saw_postkill_ipc_err
                and (
                    pipe_saw_terminal_msg
                    or (parent_killed and pipe_saw_eof)
                    or status in (STATUS_COMPLETED_MISS, STATUS_INVALID, STATUS_VAL_ERROR, STATUS_SKIPPED, STATUS_NATIVE_ERROR, STATUS_SYSTEM_ERROR)
                )
            )
        if local_val is not None:
            local_val.close(join_deadline=hard_join_deadline)
        att["teardown_s"] = round(max(0.0, time.monotonic() - decision_end), 3)
        # M2: chỉ đánh dấu `native_completed=True` khi `inst.solve()` trả về bình thường (không ném ngoại lệ)
        att["native_completed"] = bool(att["solve_returned"] is not None and att.get("native_solve_ok", False))
        att["saw_final_event"] = bool(saw_final_feas)
        att["saw_unevaluated_feas"] = bool(saw_unevaluated_feas)
        att["had_validator_error"] = bool(saw_val_error)
        # H3: tách rõ ý định vào native (đồng bộ trước inst.solve) với hoạt động native ĐÃ QUAN SÁT THỰC TẾ
        att["native_activity_confirmed"] = bool(
            att["solve_returned"] is not None
            or att["n_feas_events"] > 0
            or att["min_real_w_all_raw"] is not None
            or att["native_solve_entered_confirmed"]
        )
        att["unconfirmed_intent_elapsed_s"] = None
        t_enter_base = att["solve_entered"] if att["solve_entered"] is not None else att["solve_entry_intent_t"]
        if t_enter_base is not None:
            if att.get("last_feas_received_raw") is not None:
                att["time_to_last_feas_s"] = round(max(0.0, att["last_feas_received_raw"] - t_enter_base), 3)
            # M3: chỉ ghi `native_exposure_s` khi đã xác nhận hoạt động native thực tế (`native_activity_confirmed`);
            # các lượt chỉ mới ghi nhận ý định vào native (`intent_only`) lưu riêng ở `unconfirmed_intent_elapsed_s`.
            if not att["native_activity_confirmed"]:
                att["unconfirmed_intent_elapsed_s"] = round(max(0.0, min(decision_end, step_deadline) - t0 - t_enter_base), 3)
            elif (status == STATUS_ACCEPTED or att["late_valid"]) and att.get("feas_received_raw") is not None:
                att["native_exposure_to_feas_s"] = round(max(0.0, att["feas_received_raw"] - t_enter_base), 3)
                # M4: dùng `feas_observed_t` (lúc `pq.drain()` thấy nghiệm) để tách chi phí dựng/gửi batch (`emit_prep_s`)
                child_t = att.get("feas_observed_t") if att.get("feas_observed_t") is not None else att.get("feas_emitted_t")
                if child_t is not None and att["native_solve_entered_confirmed"]:
                    if att.get("solve_returned") is not None and child_t > att["solve_returned"]:
                        att["native_exposure_child_s"] = att["native_solve_s"] if att["native_solve_s"] is not None else round(max(0.0, att["solve_returned"] - t_enter_base), 3)
                        att["post_solve_emit_s"] = round(max(0.0, child_t - att["solve_returned"]), 4)
                    else:
                        att["native_exposure_child_s"] = round(max(0.0, child_t - t_enter_base), 3)
                        att["post_solve_emit_s"] = 0.0
                    if att.get("feas_observed_t") is not None and att.get("feas_emitted_t") is not None:
                        att["emit_prep_s"] = round(max(0.0, att["feas_emitted_t"] - att["feas_observed_t"]), 4)
                    if att.get("feas_emitted_t") is not None:
                        att["ipc_transfer_s"] = round(max(0.0, att["feas_received_raw"] - att["feas_emitted_t"]), 4)
                    att["native_exposure_s"] = att["native_exposure_child_s"]
                else:
                    att["native_exposure_s"] = att["native_exposure_to_feas_s"]
            else:
                # M2: chặn trần `native_exposure_s` theo cửa sổ thí nghiệm thực tế `[t_enter_base, step_deadline - t0]`
                # để siêu dữ liệu đến trễ sau hạn trong teardown không thổi phồng thời lượng phơi nhiễm.
                max_exp_w = max(0.0, min(decision_end, step_deadline) - t0 - t_enter_base)
                if att["native_solve_s"] is not None:
                    att["native_exposure_s"] = round(min(float(att["native_solve_s"]), max_exp_w), 3)
                elif att.get("final_received_raw") is not None:
                    att["native_exposure_s"] = round(min(max(0.0, att["final_received_raw"] - t_enter_base), max_exp_w), 3)
                else:
                    att["native_exposure_s"] = round(max_exp_w, 3)
        att["status"] = status
        if near_miss_box is not None and status != STATUS_ACCEPTED:
            near_miss_box["n"] = n
            near_miss_box["late_valid"] = bool(att["late_valid"])
            if best_near_clean is not None:
                near_miss_box["near_clean"] = best_near_clean
                near_miss_box["w"] = best_near_clean[0]
                near_miss_box["placed"] = best_near_clean[1]
            if best_invalid_feas is not None:
                near_miss_box["invalid_feas"] = best_invalid_feas
            if best_uneval_feas is not None:
                near_miss_box["uneval_feas"] = best_uneval_feas
        if attempts is not None:
            attempts.append(att)

    return status, best_out, best_w, err_msg


def _norm_status(st):
    """Chuẩn hóa trạng thái cho cả _try_n mới (C2.1) và mock unit test cũ ('ok'/'fail'/'err')."""
    if st in (STATUS_ACCEPTED, "ok"):
        return STATUS_ACCEPTED
    if st in (STATUS_NATIVE_ERROR, "err"):
        return STATUS_NATIVE_ERROR
    if st in (STATUS_SYSTEM_ERROR, STATUS_CHILD_CRASH, STATUS_IPC_ERROR, STATUS_VAL_ERROR,
              STATUS_SKIPPED, STATUS_COMPLETED_MISS, STATUS_DEADLINE, STATUS_INVALID):
        return st
    return STATUS_DEADLINE


def ladder(inp, budget, start_frac=0.5, workers=4, sep=1.02, seed=0, log=None, orient="mrr4", opts=None,
           hard_deadline=None, join_deadline=None, ckpt_path=None, ckpt_key=None, rescue_deadline=None,
           progress_cb=None, n_floor=0, t_origin=None):
    t0 = time.monotonic()
    t_ev0 = t0 if t_origin is None else t_origin
    deadline = hard_deadline if hard_deadline is not None else (t0 + float(budget))
    import spyrrow  # noqa: F401 — fail sớm trong ~1 ms nếu thiếu thư viện để nhường trọn ngân sách cho C1

    n_floor_i = max(0, int(n_floor or 0))
    _last_front_emit = [-1e9]

    def _emit_sp(kind, n_best=0, n_try=None, w_best_mm=None, detail="", extra=None, throttle_s=0.0):
        if progress_cb is None:
            return
        now_e = time.monotonic()
        if throttle_s > 0.0 and (now_e - _last_front_emit[0]) < throttle_s:
            return
        if throttle_s > 0.0:
            _last_front_emit[0] = now_e
        try:
            from interfaces import ProgressEvent, safe_emit_progress
            safe_emit_progress(progress_cb, ProgressEvent(
                kind=kind,
                elapsed_s=max(0.0, now_e - t_ev0),
                engine="sparrow:c3.1",
                n_best=max(int(n_best), n_floor_i),
                n_try=n_try,
                w_best_mm=w_best_mm,
                detail=detail,
                extra=extra or {},
            ))
        except Exception:
            pass

    L = float(inp["L"])
    per_set = sum(int(p["quantity"]) for p in inp["pieces"])
    trace, wmin, wmin_raw, attempts = [], {}, {}, []
    opts = dict(opts or {})
    wall_reclaim = bool(opts.get("wall_reclaim", True))
    probe_cap_frac = float(opts.get("probe_cap_frac", 0.15))
    jump_cap_frac = float(opts.get("jump_cap_frac", 0.25))
    soft_ceil = bool(opts.get("soft_ceil", True))
    slp_max_margin = _safe_nonneg_float(opts.get("slp_max_margin"), 45.0)
    slp_max_s = _safe_nonneg_float(opts.get("slp_max_s"), 1.8)
    # LOW-3: nếu `slp_max_s <= 0` (hoặc NaN/Inf/âm) -> tắt hẳn `slp_enabled` để không phát `near` hay gọi `warmup_slp`
    slp_enabled = bool(opts.get("slp_rescue", False)) and (slp_max_s > 0.0)

    # Kiểm trần số đỉnh O(P) TRƯỚC bất kỳ thao tác GEOS/validate_input nào (M1)
    total_verts = sum(len(p["vertices"]) for p in inp["pieces"] if "vertices" in p)
    if total_verts > MAX_VERTICES:
        if log is not None:
            log.update(total_verts=total_verts, skipped=f"total_verts={total_verts} > {MAX_VERTICES}")
        return None
    if _has_oversized_circle(inp, sep=sep, wall_reclaim=wall_reclaim, orient=orient):
        if log is not None:
            log.update(skipped="oversized_circle_for_64gon")
        return None
    # Sàng nhanh O(total_verts) trước khi spawn validator cho ca mảnh tí hon (`MAX_ITEMS // per_set << ub`):
    # dùng công thức shoelace thuần số học (0,05 ms, không gọi GEOS) với biên bảo thủ 0,25*ub_fast.
    if per_set > 0:
        a_set_fast = 0.0
        for p in inp["pieces"]:
            q_i = int(p["quantity"])
            if p.get("circle") or "radius" in p:
                r_i = float(p["radius"])
                a_set_fast += q_i * math.pi * r_i * r_i
            else:
                vs = p["vertices"]
                m_v = len(vs)
                if m_v >= 3:
                    acc = 0.0
                    for i_v in range(m_v):
                        x1, y1 = vs[i_v]
                        x2, y2 = vs[(i_v + 1) % m_v]
                        acc += x1 * y2 - x2 * y1
                    a_set_fast += q_i * abs(acc) * 0.5
        if a_set_fast > 0.0:
            ratio_fast = (L * float(inp["W"])) / a_set_fast
            if not math.isfinite(ratio_fast):
                if log is not None:
                    log.update(skipped="too_many_items_fast(overflow)")
                return None
            ub_fast = int(math.floor(ratio_fast))
            max_n_fast = MAX_ITEMS // per_set
            if ub_fast > 0 and max_n_fast < max(1, ub_fast // 4):
                if log is not None:
                    log.update(ub=ub_fast, skipped=f"too_many_items_fast(max_n={max_n_fast} < 0.25*ub={ub_fast})")
                return None

    ctx = mp.get_context("spawn")
    # Incumbent bất biến do coordinator sở hữu: (n_strict, validated_output, real_w, acceptance_t, attempt_id)
    incumbent = None
    lo = 0
    last_w = None
    eff_orient = orient
    attempt_id = 0
    last_failed_n = None
    hard_join_dl = join_deadline if join_deadline is not None else (deadline + 0.5)
    eff_rescue_dl = rescue_deadline if rescue_deadline is not None else (hard_join_dl - 0.10)

    prepped_cache = {}
    prev_incumbent = None
    verified_json_box = {}
    ub_infl_est = None
    spec = None
    val_client = _BoundedValidator(ctx, inp, ckpt_path=ckpt_path, ckpt_key=ckpt_key, init_ckpt_n=n_floor_i) if (_try_n is _TRY_N_ORIG) else None

    try:
        # C3.1: với đầu vào chuẩn an toàn (`_is_fast_prep_safe`: <= 1000 tổng đỉnh, <= 256 đỉnh/mảnh, <= 64 mảnh,
        # tọa độ thường <= 1e9, không chạy GEOS `_ub_inflated_est` in-process), tiền xử lý in-process mất < 15ms rồi
        # khởi động `_BoundedValidator` song song với `_child` đầu tiên (thu hồi ~0,62s so với C2).
        # Mọi đầu vào ngoại cỡ/bệnh lý (răng lược nhiều đỉnh, tọa độ nguyên siêu lớn...) đi qua `val_client.prep()` kill cứng được!
        prep_dl = min(deadline - 0.5, time.monotonic() + max(2.0, 0.20 * max(0.0, deadline - time.monotonic())))
        init_sym = bool(opts.get("sym_dedup", False))
        fast_prep_ok = _is_fast_prep_safe(inp)
        if val_client is not None and not fast_prep_ok:
            p_st, ub, oversized_poly, prepped0, ub_infl_est, p_err = val_client.prep(
                eff_orient, sep, wall_reclaim, init_sym, (deadline - time.monotonic() >= 5.0), prep_dl,
            )
            if p_st != "ok":
                if log is not None:
                    log.update(skipped=f"prep_{p_st}:{p_err}", t=round(time.monotonic() - t0, 2))
                return None
            if ub <= 0:
                if log is not None:
                    log.update(ub=0, skipped="ub=0")
                return None
            if oversized_poly:
                if log is not None:
                    log.update(ub=ub, skipped="oversized_polygon_for_strip")
                return None
            prepped_cache[(eff_orient, sep, wall_reclaim, init_sym)] = prepped0
        else:
            if time.monotonic() >= prep_dl:
                if log is not None:
                    log.update(skipped="prep_deadline_exceeded", t=round(time.monotonic() - t0, 2))
                return None
            try:
                import validator
                spec = validator.validate_input(inp)
                ub = int(validator.upper_bound(spec))
                if ub <= 0:
                    if log is not None:
                        log.update(ub=0, skipped="ub=0")
                    return None
                if time.monotonic() >= prep_dl:
                    if log is not None:
                        log.update(ub=ub, skipped="prep_deadline_exceeded", t=round(time.monotonic() - t0, 2))
                    return None
                if _has_oversized_polygon(inp, sep=sep, wall_reclaim=wall_reclaim, deadline=prep_dl):
                    if log is not None:
                        log.update(ub=ub, skipped="oversized_polygon_for_strip")
                    return None
                if time.monotonic() >= prep_dl:
                    if log is not None:
                        log.update(ub=ub, skipped="prep_deadline_exceeded", t=round(time.monotonic() - t0, 2))
                    return None
                if val_client is not None:
                    prepped0 = _prep_pieces(inp, eff_orient, sep, wall_reclaim, sym_dedup=init_sym, deadline=prep_dl)
                    if prepped0 is None or time.monotonic() >= prep_dl:
                        if log is not None:
                            log.update(ub=ub, skipped="prep_deadline_exceeded", t=round(time.monotonic() - t0, 2))
                        return None
                    prepped_cache[(eff_orient, sep, wall_reclaim, init_sym)] = prepped0
                    # CRITICAL-1: KHÔNG chạy GEOS `_ub_inflated_est` (chỉ để chẩn đoán log) in-process
                    # vì `Polygon.buffer()` không thể bị ngắt giữa chừng và có độ phức tạp siêu tuyến tính trên đa giác răng lược.
            except Exception as pe:
                if log is not None:
                    log.update(skipped=f"prep_error:{type(pe).__name__}: {pe}", t=round(time.monotonic() - t0, 2))
                return None

        max_n = min(ub, MAX_ITEMS // max(1, per_set))
        if ub <= 0:
            if log is not None:
                log.update(ub=ub, trace=trace, attempts=attempts, t=round(time.monotonic() - t0, 2), skipped="ub=0")
            return None
        # Tách khỏi start_frac (C2.1): luôn so trần MAX_ITEMS với mốc cố định ub // 2 (L1: tránh OverflowError khi ub > 1e308)
        half_ub = ub // 2
        if max_n < 1 or max_n < max(1, half_ub):
            if log is not None:
                log.update(ub=ub, max_n=max_n, skipped=f"max_n={max_n} < 0.5*ub ({half_ub}*{per_set} > {MAX_ITEMS})")
            return None
        # L5: kiểm tra `n_floor_i` TRƯỚC khi phát `engine_selected` để không phát sự kiện khi Sparrow bỏ qua 0 lượt
        if n_floor_i >= max_n or n_floor_i >= ub:
            if log is not None:
                log.update(ub=ub, skipped=f"n_floor_at_or_above_limit(floor={n_floor_i},max_n={max_n},ub={ub})",
                           t=round(time.monotonic() - t0, 2))
            return None

        _emit_sp("engine_selected", n_best=0, detail=f"workers={workers} orient={eff_orient} ub={ub}",
                 extra={"workers": int(workers), "orient": str(eff_orient), "ub": int(ub)})

        def _safe_try(n_val, step_dl, step_opts, nm_box=None):
            nonlocal attempt_id
            attempt_id += 1
            _emit_sp("attempt_started", n_best=lo, n_try=int(n_val), detail=f"orient={eff_orient}")
            step_seed = _attempt_seed(seed, attempt_id, n_val, eff_orient)
            try:
                # Gọi giữ đúng 13 tham số vị trí cho tương thích monkeypatch trong test cũ
                if _try_n is _TRY_N_ORIG:
                    sym_d = bool(step_opts.get("sym_dedup", False))
                    # M5: dùng đúng khoảng cách `sep1` của pha 1 khi `ws_free` bật `ws_sep1 != sep` để lọc góc nhất quán
                    eff_sep1 = float(step_opts.get("ws_sep1", sep)) if (step_opts.get("ws_free") and eff_orient != "free") else sep
                    ckey = (eff_orient, eff_sep1, wall_reclaim, sym_d)
                    if ckey not in prepped_cache:
                        p_dl2 = min(step_dl, hard_join_dl - 0.05)
                        p_st2, _ub_p, _ov2, prep2, _ub2, p_err2 = val_client.prep(
                            eff_orient, eff_sep1, wall_reclaim, sym_d, False, p_dl2,
                        )
                        if p_st2 != "ok" or prep2 is None:
                            st_p = STATUS_DEADLINE if p_st2 == "timeout" else STATUS_IPC_ERROR
                            attempts.append(dict(n=n_val, status=st_p, kill_reason=f"prep_{p_st2}:{p_err2}"))
                            return st_p, None, None, str(p_err2)
                        prepped_cache[ckey] = prep2
                    run_opts = dict(step_opts, _prepped=prepped_cache[ckey])
                    _on_w = (
                        (lambda nv, wv: _emit_sp(
                            "frontier_updated", n_best=lo, n_try=int(nv), w_best_mm=float(wv),
                            detail=f"over={max(0.0, float(wv) - L):.2f}mm", throttle_s=0.35,
                        ))
                        if progress_cb is not None else None
                    )
                    raw = _try_n(
                        ctx, inp, spec, n_val, step_dl, t0, workers, sep, step_seed,
                        eff_orient, run_opts, trace, wmin, attempts=attempts, hard_join_deadline=hard_join_dl,
                        wmin_raw=wmin_raw, val_client=val_client, verified_json_box=verified_json_box,
                        near_miss_box=nm_box, on_w_update=_on_w,
                    )
                else:
                    raw = _try_n(
                        ctx, inp, spec, n_val, step_dl, t0, workers, sep, step_seed,
                        eff_orient, step_opts, trace, wmin,
                    )
                st_raw, out_val, w_ok, err_val = raw
                return _norm_status(st_raw), out_val, w_ok, err_val
            except Exception as e:
                err_s = f"{type(e).__name__}: {e}"
                trace.append((n_val, round(time.monotonic() - t0, 1), None, f"exc:{err_s[:80]}"))
                attempts.append(dict(n=n_val, status=STATUS_IPC_ERROR, kill_reason=f"coordinator_exc:{type(e).__name__}"))
                return STATUS_IPC_ERROR, None, None, err_s

        def _try_slp_rescue(n_val, nm_box, max_dl):
            if not (slp_enabled and val_client is not None and nm_box and slp_max_s > 0.0):
                return None
            if nm_box.get("n") != n_val:
                return None
            # MEDIUM-1: không lãng phí thời gian cứu hay ghi đè khi n_val đã được xác minh hợp lệ (`late_valid` / `verified_json_box`)
            if int(verified_json_box.get("n", 0)) >= n_val or nm_box.get("late_valid") or (attempts and attempts[-1].get("late_valid")):
                return None

            uneval_cand = nm_box.get("uneval_feas")
            invalid_cand = nm_box.get("invalid_feas")
            near_cand = nm_box.get("near_clean")
            if near_cand is None and nm_box.get("placed") is not None and math.isfinite(float(nm_box.get("w", float("inf")))):
                near_cand = (float(nm_box["w"]), nm_box["placed"])
            if near_cand is not None:
                w_nc = float(near_cand[0])
                if not math.isfinite(w_nc) or w_nc > L + slp_max_margin or not near_cand[1]:
                    near_cand = None
            if invalid_cand is not None:
                w_ic = float(invalid_cand[0])
                if not math.isfinite(w_ic) or w_ic > L + slp_max_margin or not invalid_cand[1]:
                    invalid_cand = None
            if uneval_cand is not None:
                w_uc = float(uneval_cand[0])
                if not math.isfinite(w_uc) or not uneval_cand[1]:
                    uneval_cand = None
            if uneval_cand is None and invalid_cand is None and near_cand is None:
                return None

            overall_dl = min(float(max_dl), time.monotonic() + slp_max_s)
            if overall_dl - time.monotonic() < 0.35:
                if attempts:
                    attempts[-1]["slp_rescue"] = {"attempted": False, "rescued": False, "reason": "insufficient_budget"}
                return None

            w_init_ev = float(near_cand[0]) if near_cand is not None else float((invalid_cand or uneval_cand)[0])
            _emit_sp("rescue_started", n_best=lo, n_try=int(n_val), w_best_mm=w_init_ev, detail="Trans-SLP/HiGHS")
            rescue_closed = [False]

            def _close_rescue(nb_val, w_ev, det):
                if not rescue_closed[0]:
                    rescue_closed[0] = True
                    _emit_sp("rescue_finished", n_best=int(nb_val), n_try=int(n_val), w_best_mm=w_ev, detail=det)

            last_diag = None
            last_st = None
            try:
                # HIGH-R2-1: KHÔNG dùng sub-deadline kill cứng ngắn giữa các giai đoạn (sẽ giết tiến trình kiểm định đang ấm
                # và làm chết luôn giai đoạn tiếp theo). Toàn bộ 3 giai đoạn dùng chung hạn kill cứng `overall_dl`;
                # riêng giai đoạn 2 (`invalid_feas`) dùng giới hạn mềm `slp_cap_s` bên trong SLP khi còn `near_clean`!

                # Ưu tiên 1: kiểm định nhanh ứng viên `feas` chưa kịp đánh giá tại step_deadline
                if uneval_cand is not None and overall_dl - time.monotonic() >= 0.25:
                    w_u, placed_u = uneval_cand
                    v_st, v_valid, v_n, v_out, v_json, v_err = val_client.check(
                        placed_u, wall_reclaim, overall_dl, expected_n=n_val, allow_respawn=True,
                    )
                    if v_valid and v_n == n_val and v_json is not None and n_val > int(verified_json_box.get("n", 0)):
                        verified_json_box["n"] = n_val
                        verified_json_box["json"] = v_json
                    if v_st == "ok" and v_valid and v_n == n_val and v_out is not None:
                        u_diag = {"attempted": True, "rescued": True, "reason": "uneval_feas_validated", "sx0": round(w_u, 3), "sx1": round(w_u, 3)}
                        if attempts:
                            attempts[-1]["slp_rescue"] = u_diag
                            attempts[-1]["slp_rescue_status"] = "ok"
                        trace.append((n_val, round(time.monotonic() - t0, 1), round(w_u, 2), "uneval_feas_ok"))
                        _close_rescue(n_val, w_u, "uneval_feas_ok")
                        return v_out, w_u
                    if v_valid and v_n == n_val:
                        u_diag = {"attempted": True, "rescued": True, "reason": "uneval_feas_overtime_valid", "sx0": round(w_u, 3), "sx1": round(w_u, 3)}
                        if attempts:
                            attempts[-1]["slp_rescue"] = u_diag
                            attempts[-1]["slp_rescue_status"] = v_st
                        trace.append((n_val, round(time.monotonic() - t0, 1), round(w_u, 2), "uneval_feas_overtime_valid"))
                        _close_rescue(n_val if v_json is not None else lo, w_u, "uneval_feas_overtime_valid")
                        return None
                    u_tag = v_err or ("invalid" if v_st == "ok" else v_st)
                    last_diag = {"attempted": True, "rescued": False, "reason": f"uneval_feas_{u_tag}", "sx0": round(w_u, 3)}
                    last_st = v_st
                    if v_st == "ok" and not v_valid:
                        if w_u <= L + slp_max_margin and (invalid_cand is None or w_u < float(invalid_cand[0])):
                            invalid_cand = (w_u, placed_u)

                # Ưu tiên 2: sửa vi phạm vi mô trên `invalid_feas` với giới hạn mềm theo `slp_avail` thực (HIGH-R3-2)
                # khi còn `near_clean` (nhường >= 75% `slp_avail` cho giai đoạn 3 và giữ tiến trình kiểm định sống + ấm!)
                if invalid_cand is not None and overall_dl - time.monotonic() >= 0.25:
                    w_inv, placed_inv = invalid_cand
                    soft_cap = 0.45 if near_cand is not None else None
                    soft_frac = 0.25 if near_cand is not None else None
                    r_st, r_valid, r_n, r_out, r_json, r_diag, _r_err = val_client.rescue(
                        placed_inv, overall_dl, expected_n=n_val, max_margin=slp_max_margin,
                        slp_cap_s=soft_cap, slp_cap_frac=soft_frac,
                    )
                    last_diag, last_st = r_diag, r_st
                    if r_valid and r_n == n_val and r_json is not None and n_val > int(verified_json_box.get("n", 0)):
                        verified_json_box["n"] = n_val
                        verified_json_box["json"] = r_json
                    if r_st == "ok" and r_valid and r_n == n_val and r_out is not None:
                        r_w = float((r_diag or {}).get("sx1") or L)
                        if attempts:
                            attempts[-1]["slp_rescue"] = r_diag
                            attempts[-1]["slp_rescue_status"] = r_st
                        trace.append((n_val, round(time.monotonic() - t0, 1), round(r_w, 2), "slp_rescue_repair_ok"))
                        _close_rescue(n_val, r_w, "slp_rescue_repair_ok")
                        return r_out, r_w
                    if r_valid and r_n == n_val:
                        if attempts:
                            attempts[-1]["slp_rescue"] = dict(r_diag or {}, reason="slp_rescue_overtime_valid")
                            attempts[-1]["slp_rescue_status"] = r_st
                        trace.append((n_val, round(time.monotonic() - t0, 1), round(w_inv, 2), "slp_rescue_overtime_valid"))
                        _close_rescue(n_val if r_json is not None else lo, w_inv, "slp_rescue_overtime_valid")
                        return None

                # Ưu tiên 3: nén ứng viên `near_clean` sạch khoảng cách với toàn bộ phần ngân sách còn lại
                if near_cand is not None and overall_dl - time.monotonic() >= 0.25:
                    w_nm, placed_nm = near_cand
                    r_st, r_valid, r_n, r_out, r_json, r_diag, _r_err = val_client.rescue(
                        placed_nm, overall_dl, expected_n=n_val, max_margin=slp_max_margin,
                    )
                    last_diag, last_st = r_diag, r_st
                    if r_valid and r_n == n_val and r_json is not None and n_val > int(verified_json_box.get("n", 0)):
                        verified_json_box["n"] = n_val
                        verified_json_box["json"] = r_json
                    if r_st == "ok" and r_valid and r_n == n_val and r_out is not None:
                        r_w = float((r_diag or {}).get("sx1") or L)
                        if attempts:
                            attempts[-1]["slp_rescue"] = r_diag
                            attempts[-1]["slp_rescue_status"] = r_st
                        trace.append((n_val, round(time.monotonic() - t0, 1), round(r_w, 2), "slp_rescue_ok"))
                        _close_rescue(n_val, r_w, "slp_rescue_ok")
                        return r_out, r_w
                    if r_valid and r_n == n_val:
                        # MEDIUM-R2-2 & LOW-R3-2: đồng nhất reason & trace tag `slp_rescue_overtime_valid`
                        if attempts:
                            attempts[-1]["slp_rescue"] = dict(r_diag or {}, reason="slp_rescue_overtime_valid")
                            attempts[-1]["slp_rescue_status"] = r_st
                        trace.append((n_val, round(time.monotonic() - t0, 1), round(w_nm, 2), "slp_rescue_overtime_valid"))
                        _close_rescue(n_val if r_json is not None else lo, w_nm, "slp_rescue_overtime_valid")
                        return None

                if attempts and last_diag is not None:
                    attempts[-1]["slp_rescue"] = last_diag
                    attempts[-1]["slp_rescue_status"] = last_st
                reason_tag = (last_diag or {}).get("reason") or last_st or "no_candidate"
                w_log = float(near_cand[0]) if near_cand is not None else float((invalid_cand or uneval_cand)[0])
                trace.append((n_val, round(time.monotonic() - t0, 1), round(w_log, 2), f"slp_rescue_miss:{str(reason_tag)[:40]}"))
                _close_rescue(lo, w_log, f"miss:{str(reason_tag)[:40]}")
                return None
            finally:
                _close_rescue(lo, w_init_ev, "rescue_aborted")

        # --- Pha A: tìm nghiệm hợp lệ đầu tiên lo >= 1 (nếu đã có `n_floor_i`, bắt đầu từ `n_floor_i + 1`) ---
        ub_clamped = min(ub, max_n * 4 + 1)
        n_base = max(1, min(max_n, int(start_frac * ub_clamped)))
        n = max(n_base, n_floor_i + 1) if n_floor_i > 0 else n_base
        n_half = max(1, min(max_n, ub // 2))
        probe_ceiling = None
        probe_wmin = None

        while lo == 0 and time.monotonic() < deadline - 1.5:
            rem = deadline - time.monotonic()
            if n_floor_i > 0 and n == n_floor_i + 1:
                cap = rem
            else:
                cap = min(rem, max(10.0, probe_cap_frac * rem)) if n > 1 else min(rem, max(12.0, 0.40 * rem))
            want_nm_a = bool(slp_enabled and (n == 1 or (n_floor_i > 0 and n == n_floor_i + 1)))
            probe_opts = dict(
                opts, ws_free=False, finish_pad=min(float(opts.get("finish_pad", 0.0)), 1.0),
                slp_rescue=want_nm_a,
            )
            nm_box_a = {} if want_nm_a else None
            st, out, w_ok, err = _safe_try(n, min(deadline, time.monotonic() + cap), probe_opts, nm_box=nm_box_a)
            if st == STATUS_ACCEPTED:
                lo, last_w = n, w_ok
                # L1: dùng mốc `final_received_raw` tại thời điểm chấp nhận thay vì thời gian sau teardown
                acc_t = (attempts[-1].get("final_received_raw") if attempts else None)
                t_acc = round(acc_t if acc_t is not None else (time.monotonic() - t0), 3)
                incumbent = (n, out, w_ok, t_acc, attempt_id)
                if int(n) > n_floor_i:
                    _emit_sp("incumbent_validated", n_best=int(n), n_try=int(n), w_best_mm=w_ok, detail="phase_a")
                break
            if want_nm_a and st in (STATUS_DEADLINE, STATUS_COMPLETED_MISS, STATUS_INVALID):
                rescued_a = _try_slp_rescue(n, nm_box_a, max(deadline, eff_rescue_dl) if n == 1 else eff_rescue_dl)
                if rescued_a is not None:
                    r_out, r_w = rescued_a
                    lo, last_w = n, r_w
                    incumbent = (n, r_out, r_w, round(time.monotonic() - t0, 3), attempt_id)
                    if int(n) > n_floor_i:
                        _emit_sp("incumbent_validated", n_best=int(n), n_try=int(n), w_best_mm=r_w, detail="slp_rescue")
                    break
            if st == STATUS_NATIVE_ERROR:
                if eff_orient != "free":
                    eff_orient = "free"
                    continue
                if log is not None:
                    log.update(ub=ub, ub_inflated_est=ub_infl_est, trace=trace, attempts=attempts,
                               t=round(time.monotonic() - t0, 2), err=err)
                return None
            if st in (STATUS_SYSTEM_ERROR, STATUS_CHILD_CRASH, STATUS_IPC_ERROR, STATUS_VAL_ERROR, STATUS_SKIPPED):
                if log is not None:
                    log.update(ub=ub, ub_inflated_est=ub_infl_est, trace=trace, attempts=attempts,
                               t=round(time.monotonic() - t0, 2), err=err)
                return None
            if probe_ceiling is None or n < probe_ceiling:
                probe_ceiling = n
                # Không kế thừa `probe_wmin` cũ của mức n cao hơn khi mức thấp hơn thiếu telemetry độ rộng (L2)
                probe_wmin = wmin_raw.get(n, wmin[n][0]) if n in wmin else None
            elif n == probe_ceiling and n in wmin:
                probe_wmin = wmin_raw.get(n, wmin[n][0])
            if n <= max(1, n_floor_i + 1 if n_floor_i > 0 else 1):
                if log is not None:
                    log.update(ub=ub, ub_inflated_est=ub_infl_est, trace=trace, attempts=attempts,
                               t=round(time.monotonic() - t0, 2), wmin_fail=wmin.get(n))
                return None
            # Nếu khởi đầu cao hơn 50% (vd start_frac=0.70) mà probe thất bại: chặn trên ở mức 50% an toàn
            w_n = wmin_raw.get(n, wmin[n][0]) if n in wmin else None
            if w_n is not None and w_n > L:
                n_down = max(1, min(n - 1, int(n * L / w_n * 0.90)))
                if n > n_half:
                    n_down = min(n_down, n_half)
            else:
                n_down = n_half if n > n_half else max(1, n // 2)
            n = max(n_down, n_floor_i + 1) if n_floor_i > 0 else n_down

        if incumbent is None:
            if log is not None:
                log.update(ub=ub, ub_inflated_est=ub_infl_est, trace=trace, attempts=attempts,
                           t=round(time.monotonic() - t0, 2), wmin_fail=wmin.get(n))
            return None

        # --- Pha B: leo thang có chặn overshoot (khung mềm) + tìm kiếm tối đa tại đúng biên lo + 1 ---
        # Bọc toàn bộ Pha B + cập nhật log trong try/except để KHÔNG ngoại lệ nào làm mất `incumbent` đã chấp nhận!
        jump_ceiling = probe_ceiling if (probe_ceiling is not None and probe_ceiling > lo) else None
        ceil_wmin = probe_wmin if jump_ceiling is not None else None
        consec_overshoots = 0

        try:
            # Thoát ngay chỉ khi đạt cận trên chứng nhận `lo >= ub` (không dùng MAX_ITEMS làm chứng nhận tối ưu)
            while lo + 1 <= max_n and lo < ub and time.monotonic() < deadline - 1.5:
                rem = deadline - time.monotonic()
                if jump_ceiling is not None and jump_ceiling > lo + 1:
                    if consec_overshoots <= 1 and ceil_wmin is not None and math.isfinite(ceil_wmin) and ceil_wmin > L:
                        n_try = int(jump_ceiling * L / ceil_wmin * 0.96)
                        n_try = max(lo + 1, min(jump_ceiling - 1, n_try))
                    else:
                        n_try = (lo + jump_ceiling) // 2
                elif jump_ceiling is not None and jump_ceiling == lo + 1:
                    if not soft_ceil:
                        break
                    n_try = lo + 1
                elif jump_ceiling is None and last_w is not None and math.isfinite(last_w) and last_w > 1e-9:
                    n_try = min(max_n, max(lo + 1, int(lo * L / last_w)))
                else:
                    n_try = lo + 1

                is_frontier = (n_try == lo + 1)
                if is_frontier:
                    step_dl = deadline
                    step_opts = opts
                    nm_box_b = {} if slp_enabled else None
                else:
                    cap = min(rem, max(10.0, jump_cap_frac * rem))
                    step_dl = min(deadline, time.monotonic() + cap)
                    step_opts = dict(
                        opts, ws_free=False, finish_pad=min(float(opts.get("finish_pad", 0.0)), 1.0),
                        slp_rescue=False,
                    )
                    nm_box_b = None

                st, out, w_ok, err = _safe_try(n_try, step_dl, step_opts, nm_box=nm_box_b)
                if st == STATUS_ACCEPTED:
                    prev_incumbent = incumbent
                    lo = n_try
                    last_w = w_ok if (w_ok is not None and math.isfinite(w_ok)) else None
                    acc_t = (attempts[-1].get("final_received_raw") if attempts else None)
                    t_acc = round(acc_t if acc_t is not None else (time.monotonic() - t0), 3)
                    incumbent = (n_try, out, last_w, t_acc, attempt_id)
                    if int(n_try) > n_floor_i:
                        _emit_sp("incumbent_validated", n_best=int(n_try), n_try=int(n_try), w_best_mm=last_w, detail="phase_b")
                    consec_overshoots = 0
                    if jump_ceiling is not None and lo >= jump_ceiling:
                        jump_ceiling, ceil_wmin = None, None
                    continue
                if st == STATUS_NATIVE_ERROR:
                    if eff_orient != "free":
                        eff_orient = "free"
                        continue
                    last_failed_n = n_try
                    break
                if st in (STATUS_SYSTEM_ERROR, STATUS_CHILD_CRASH, STATUS_IPC_ERROR, STATUS_VAL_ERROR, STATUS_SKIPPED):
                    last_failed_n = n_try
                    break
                if is_frontier:
                    if slp_enabled and st in (STATUS_DEADLINE, STATUS_COMPLETED_MISS, STATUS_INVALID):
                        rescued_b = _try_slp_rescue(n_try, nm_box_b, eff_rescue_dl)
                        if rescued_b is not None:
                            r_out, r_w = rescued_b
                            prev_incumbent = incumbent
                            lo = n_try
                            last_w = r_w
                            incumbent = (n_try, r_out, r_w, round(time.monotonic() - t0, 3), attempt_id)
                            if int(n_try) > n_floor_i:
                                _emit_sp("incumbent_validated", n_best=int(n_try), n_try=int(n_try), w_best_mm=r_w, detail="slp_rescue")
                            consec_overshoots = 0
                            if jump_ceiling is not None and lo >= jump_ceiling:
                                jump_ceiling, ceil_wmin = None, None
                            continue
                    last_failed_n = n_try
                    break
                jump_ceiling = n_try
                ceil_wmin = wmin_raw.get(n_try, wmin[n_try][0]) if n_try in wmin else None
                _emit_sp("frontier_updated", n_best=lo, n_try=int(n_try), w_best_mm=ceil_wmin, detail="overshoot_bracket", throttle_s=0.15)
                consec_overshoots += 1
                last_w = None
        except Exception as pe:
            trace.append((lo, round(time.monotonic() - t0, 1), None, f"phase_b_exc:{type(pe).__name__}"))

        if log is not None:
            try:
                log.update(
                    ub=ub,
                    ub_inflated_est=ub_infl_est,
                    n_best=incumbent[0],
                    t_best=incumbent[3],
                    trace=trace,
                    attempts=attempts,
                    t=round(time.monotonic() - t0, 2),
                    wmin_fail=wmin.get(last_failed_n) if last_failed_n is not None else None,
                    orient_used=eff_orient,
                )
                if prev_incumbent is not None:
                    log["_fallback_out"] = prev_incumbent[1]
            except Exception:
                pass
        return incumbent[1]
    finally:
        # Luôn xuất `verified_json_box` ra `log` trong outer finally để bảo toàn nghiệm RAM đã xác minh
        # ngay cả khi Pha A thoát sớm do `val_overtime` và lỗi ghi đĩa checkpoint xảy ra đồng thời (H1).
        if log is not None and verified_json_box:
            try:
                if verified_json_box.get("json") is not None:
                    log["_verified_json"] = verified_json_box["json"]
                    log["_verified_json_n"] = int(verified_json_box.get("n", 0))
            except Exception:
                pass
        if val_client is not None:
            close_dl = max(hard_join_dl, eff_rescue_dl + 0.08) if slp_enabled else hard_join_dl
            val_client.close(join_deadline=close_dl)


_TRY_N_ORIG = _try_n
