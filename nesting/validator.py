"""Validator độc lập (oracle của đội) cho đề IT Hackathon 2026 — vòng loại.

Khác checker.py bản B0:
  * Broad-phase dùng AABB thật của hình (hình tròn = [cx-r, cy-r, cx+r, cy+r]) nới GAP+EPS mọi hướng,
    truy vấn thuần hộp bao theo lô thích nghi (`query_chunk = max(1, min(256, 262144 // N))`) + kiểm cặp theo lô
    (`PAIR_CHUNK = 4096`) để vừa đối xứng bất biến thứ tự vừa chống bùng nổ RAM O(N^2).
  * Narrow-phase chính xác: polygon-polygon = shapely.distance (0 nếu giao/chứa nhau),
    tròn-polygon = distance(tâm, polygon) - r (0 nếu tâm nằm trong), tròn-tròn = |c1-c2| - r1 - r2.
  * Kiểm schema đầu vào/đầu ra chặt: NaN/Infinity, bool làm số, thiếu trường, sai kích thước mảng;
    hỗ trợ 2 chế độ đầu vào: `research` (mặc định, tương thích ngược) và `competition_strict` (ép đúng giới hạn đề).
  * Trả cả điểm "raw" (bỏ các bộ vi phạm) và "strict" (bất kỳ lỗi nào => n = 0, WA = L*W, kèm `utilization_strict`).
  * Chế độ `include_diagnostics=True` (tùy chọn cho Web Visual QA) trả danh sách lỗi có cấu trúc kèm điểm chứng kiến
    `(p1, p2)` và `min_gap_mm` / `tightest_pair` / `min_gap_exact`.

Đây KHÔNG phải checker chính thức của BTC; nó mô phỏng đúng các quy tắc đã viết trong đề.
"""
import json
import math
import time
from collections import defaultdict

import numpy as np
import shapely
from shapely.geometry import Point, Polygon

GAP = 1.0
EPS = 1e-6
QUERY_BUDGET_PAIRS = 262144
QUERY_CHUNK_MAX = 256
PAIR_CHUNK = 4096
VALID_INPUT_MODES = ("research", "competition_strict")


class InputError(ValueError):
    pass


def _reject_constant(c):
    raise ValueError(f"giá trị không hữu hạn trong JSON: {c}")


def load_json_strict(text):
    """json.loads nhưng từ chối NaN / Infinity / -Infinity (json mặc định của Python chấp nhận)."""
    return json.loads(text, parse_constant=_reject_constant)


def _is_num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return False
    try:
        return math.isfinite(float(x))
    except OverflowError:
        return False


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def signed_area(v):
    """Diện tích có dấu bất biến tịnh tiến (dịch về đỉnh đầu tiên ở float64 trước shoelace để giảm triệt tiêu số học)."""
    try:
        va = np.asarray(v, dtype=np.float64)
    except (OverflowError, TypeError, ValueError):
        return float("nan")
    if va.ndim != 2 or va.shape[0] < 3 or va.shape[1] != 2:
        return 0.0
    if not np.all(np.isfinite(va)):
        return float("nan")
    dx = va[:, 0] - va[0, 0]
    dy = va[:, 1] - va[0, 1]
    return float((np.dot(dx, np.roll(dy, -1)) - np.dot(np.roll(dx, -1), dy)) / 2.0)


def validate_input(inp, mode="research"):
    """Kiểm đầu vào theo cam kết của đề. Trả spec chuẩn hóa; ném InputError nếu sai. Không sửa đỉnh gốc.

    `mode`:
      - `"research"` (mặc định): ghi cảnh báo mềm khi vượt trần đề (`> 30` loại, `> 40` mảnh, `> 256` đỉnh, bán kính/L/W thực).
      - `"competition_strict"`: áp cứng đúng cam kết đề thi (L/W/radius nguyên dương, `1..30` loại, tổng `1..40` mảnh/bộ, `3..256` đỉnh).
    """
    if mode not in VALID_INPUT_MODES:
        raise ValueError(f"mode không hợp lệ: {mode!r} (chỉ chấp nhận {VALID_INPUT_MODES})")
    strict = (mode == "competition_strict")
    if not isinstance(inp, dict):
        raise InputError("đầu vào không phải object")
    L, W = inp.get("L"), inp.get("W")
    types, warnings = {}, []
    if strict:
        if not (_is_int(L) and _is_int(W) and _is_num(L) and _is_num(W) and L > 0 and W > 0):
            raise InputError("L/W phải là số nguyên dương hữu hạn trong chế độ competition_strict")
    else:
        if not (_is_num(L) and _is_num(W) and L > 0 and W > 0):
            raise InputError("L/W không hợp lệ")
        if not _is_int(L) or not _is_int(W):
            warnings.append(f"L/W không nguyên ({L}, {W})")
    L_f, W_f = float(L), float(W)
    if not (math.isfinite(L_f * W_f) and L_f * W_f > 0.0):
        raise InputError("diện tích tấm L*W tràn số thực hữu hạn")
    pieces = inp.get("pieces")
    if not isinstance(pieces, list):
        raise InputError("thiếu pieces")
    if strict and len(pieces) == 0:
        raise InputError("pieces không được rỗng trong chế độ competition_strict")
    if strict and len(pieces) > 30:
        raise InputError(f"{len(pieces)} loại mảnh > 30 (vượt giới hạn đề)")

    total_qty = 0
    for k, p in enumerate(pieces):
        if not isinstance(p, dict):
            raise InputError(f"pieces[{k}] không phải object")
        pid = p.get("id")
        if not isinstance(pid, str) or not pid or pid in types:
            raise InputError(f"pieces[{k}]: id thiếu/trùng: {pid!r}")
        q = p.get("quantity")
        if not (_is_int(q) and _is_num(q) and q >= 1):
            raise InputError(f"{pid}: quantity không hợp lệ: {q!r}")
        total_qty += q
        if strict and total_qty > 40:
            raise InputError(f"tổng số mảnh một bộ ({total_qty}) > 40 (vượt giới hạn đề)")
        has_v, has_r = "vertices" in p, "radius" in p
        if has_v == has_r:
            raise InputError(f"{pid}: phải có đúng một trong vertices/radius")
        if has_r:
            r = p["radius"]
            if not (_is_num(r) and r >= 1):
                raise InputError(f"{pid}: radius không hợp lệ: {r!r}")
            r_f = float(r)
            area_c = math.pi * r_f * r_f
            if not math.isfinite(area_c):
                raise InputError(f"{pid}: diện tích hình tròn tràn số thực hữu hạn")
            if not _is_int(r):
                if strict:
                    raise InputError(f"{pid}: radius phải là số nguyên >= 1 (nhận {r!r})")
                warnings.append(f"{pid}: radius không nguyên ({r})")
            types[pid] = dict(id=pid, qty=q, circle=True, radius=r_f, verts=None,
                              area=area_c)
        else:
            v = p["vertices"]
            if not (isinstance(v, list) and len(v) >= 3 and all(
                    isinstance(a, list) and len(a) == 2 and _is_num(a[0]) and _is_num(a[1]) for a in v)):
                raise InputError(f"{pid}: vertices sai định dạng")
            if len(v) > 256:
                if strict:
                    raise InputError(f"{pid}: {len(v)} đỉnh > 256 (vượt giới hạn đề)")
                warnings.append(f"{pid}: {len(v)} đỉnh > 256")
            va = np.asarray(v, dtype=np.float64)
            sa = signed_area(va)
            if not (math.isfinite(sa) and sa > 0.0):
                raise InputError(f"{pid}: diện tích có dấu <= 0 (không CCW hoặc suy biến)")
            poly = Polygon(va)
            if not poly.is_valid or not poly.is_simple or poly.area <= 0.0:
                raise InputError(f"{pid}: đa giác không đơn")
            types[pid] = dict(id=pid, qty=q, circle=False, radius=0.0, verts=va, area=float(sa))
    if len(types) > 30:
        warnings.append(f"{len(types)} loại mảnh > 30")
    if total_qty > 40:
        warnings.append("tổng số mảnh một bộ > 40")
    try:
        set_area = sum(float(t["qty"]) * float(t["area"]) for t in types.values())
    except OverflowError:
        raise InputError("tổng diện tích bộ mảnh tràn số thực hữu hạn")
    if not math.isfinite(set_area):
        raise InputError("tổng diện tích bộ mảnh tràn số thực hữu hạn")
    return dict(L=L_f, W=W_f, types=types, set_area=set_area, warnings=warnings, mode=mode)


def upper_bound(spec):
    """Cận trên diện tích bảo thủ floor(LW/A_set); nhân (1+1e-12) để không bao giờ đánh giá thấp do làm tròn."""
    sa = float(spec["set_area"])
    if not math.isfinite(sa) or sa <= 0.0:
        return 0
    lw = float(spec["L"]) * float(spec["W"])
    if not math.isfinite(lw) or lw <= 0.0:
        return 0
    ratio = lw / sa * (1.0 + 1e-12)
    if not math.isfinite(ratio) or ratio < 0.0:
        # M2: khi A_set rất nhỏ làm lw/sa tràn float64 -> tính cận trên nguyên chính xác bằng Fraction
        from fractions import Fraction
        frac = Fraction.from_float(lw) / Fraction.from_float(sa)
        return int((frac * (10**12 + 1)) // (10**12))
    return int(math.floor(ratio))


def fit_rigid(src, dst):
    """Phép xoay + dời khớp nhất src -> dst (trung bình đỉnh + số phức, như đề mô tả).
    Dịch về đỉnh gốc `a[0]` / `b[0]` và chuẩn hóa biên độ trước khi chia `s / abs(s)` để bất biến tịnh tiến
    (±1e11) và không bị tràn/triệt tiêu `nan` ở thang cực nhỏ (`1e-160`) hoặc cực lớn (`1e200`).
    Trả (đa giác khớp, độ lệch lớn nhất). Phép lật/scale không khớp được => độ lệch lớn."""
    try:
        a = np.asarray(src, dtype=np.float64)
        b = np.asarray(dst, dtype=np.float64)
    except (OverflowError, TypeError, ValueError):
        return np.empty((0, 2), dtype=np.float64), float("inf")
    if a.ndim != 2 or b.ndim != 2 or a.shape != b.shape or a.shape[0] < 1 or a.shape[1] != 2:
        return np.empty((0, 2), dtype=np.float64), float("inf")
    if not (np.all(np.isfinite(a)) and np.all(np.isfinite(b))):
        return np.empty((0, 2), dtype=np.float64), float("inf")
    with np.errstate(over="ignore", invalid="ignore"):
        a0 = a - a[0]
        b0 = b - b[0]
        za = a0[:, 0] + 1j * a0[:, 1]
        zb = b0[:, 0] + 1j * b0[:, 1]
        ca, cb = za.mean(), zb.mean()
        da = za - ca
        db = zb - cb
        sa = float(np.max(np.abs(da)))
        sb = float(np.max(np.abs(db)))
        if sa > 0.0 and sb > 0.0 and math.isfinite(sa) and math.isfinite(sb):
            s = np.sum(np.conj(da / sa) * (db / sb))
            abs_s = abs(s)
            rot = (s / abs_s) if (abs_s > 0.0 and math.isfinite(abs_s)) else 1.0
        else:
            rot = 1.0
        fitted0 = cb + rot * da
        dev = float(np.max(np.abs(fitted0 - zb)))
        fitted = np.stack([b[0, 0] + fitted0.real, b[0, 1] + fitted0.imag], axis=1)
    if not (math.isfinite(dev) and np.all(np.isfinite(fitted))):
        return np.empty((0, 2), dtype=np.float64), float("inf")
    return fitted, dev


def _witness_points(g1, r1, g2, r2):
    """Tính 2 điểm chứng kiến `(p1, p2)` trên ranh giới thực của cặp hình `(g1, r1)` và `(g2, r2)`.
    Trả `(None, None)` nếu không xác định (tâm trùng nhau hoặc tâm hình tròn nằm bên trong đa giác)."""
    try:
        # Cả hai là hình tròn
        if r1 > 0.0 and r2 > 0.0:
            x1, y1 = float(g1.x), float(g1.y)
            x2, y2 = float(g2.x), float(g2.y)
            dx, dy = x2 - x1, y2 - y1
            dc = math.hypot(dx, dy)
            if dc < 1e-12:
                return None, None
            ux, uy = dx / dc, dy / dc
            if dc <= r1 + r2:
                # Đang chồng lấn/chứa nhau: chọn điểm đại diện nằm chắc chắn bên trong C1 ∩ C2 (L2)
                t_mid = 0.5 * (min(r1, dc + r2) + max(dc - r2, -r1))
                mid_x = x1 + ux * t_mid
                mid_y = y1 + uy * t_mid
                return [round(mid_x, 6), round(mid_y, 6)], [round(mid_x, 6), round(mid_y, 6)]
            return (
                [round(x1 + ux * r1, 6), round(y1 + uy * r1, 6)],
                [round(x2 - ux * r2, 6), round(y2 - uy * r2, 6)],
            )

        # Một tròn, một đa giác
        if r1 > 0.0 or r2 > 0.0:
            swapped = (r2 > 0.0)
            c_pt, r_c, poly = (g2, r2, g1) if swapped else (g1, r1, g2)
            # Nếu tâm hình tròn nằm trong hoặc trên biên đa giác => không xác định điểm ranh giới phía ngoài
            if poly.covers(c_pt):
                return None, None
            line = shapely.shortest_line(c_pt, poly)
            if line is None or line.is_empty:
                return None, None
            coords = list(line.coords)
            if len(coords) < 2:
                return None, None
            cx, cy = float(coords[0][0]), float(coords[0][1])
            px, py = float(coords[-1][0]), float(coords[-1][1])
            dx, dy = px - cx, py - cy
            dc = math.hypot(dx, dy)
            if dc < 1e-12:
                return None, None
            ux, uy = dx / dc, dy / dc
            if dc <= r_c:
                pt_c = [round(px, 6), round(py, 6)]
                pt_p = [round(px, 6), round(py, 6)]
            else:
                pt_c = [round(cx + ux * r_c, 6), round(cy + uy * r_c, 6)]
                pt_p = [round(px, 6), round(py, 6)]
            return (pt_p, pt_c) if swapped else (pt_c, pt_p)

        # Cả hai là đa giác
        if g1.intersects(g2):
            inter = g1.intersection(g2)
            if not inter.is_empty:
                rp = inter.representative_point()
                pt = [round(float(rp.x), 6), round(float(rp.y), 6)]
                return pt, pt
            return None, None
        line = shapely.shortest_line(g1, g2)
        if line is None or line.is_empty:
            return None, None
        coords = list(line.coords)
        if len(coords) < 2:
            return None, None
        return (
            [round(float(coords[0][0]), 6), round(float(coords[0][1]), 6)],
            [round(float(coords[-1][0]), 6), round(float(coords[-1][1]), 6)],
        )
    except Exception:
        return None, None


def _gap_violations_scan(geoms, rads, gap=GAP, eps=EPS, max_violations=None, fast_fail=False):
    """Lõi quét vi phạm khe theo lô chống OOM.
    Trả `(violations_list, has_any_violation, truncated)`:
      - `boxes` đã nới `± r_i` cho mọi hình tròn nên `bb` là AABB thật của từng hình.
      - Truy vấn `q = bb ± (gap + eps)` theo lô thích nghi `query_chunk = max(1, min(256, 262144 // m))`
        bằng `STRtree.query(q_chunk, predicate=None)` (thuần hộp bao) và ánh xạ chỉ số cục bộ sang chỉ số toàn cục `ii = local_i + start`.
      - Không bao giờ âm thầm bỏ qua cặp chưa kiểm rồi trả `has_any_violation=False`!
    """
    m = len(geoms)
    if m < 2:
        return [], False, False

    g = np.array(geoms, dtype=object)
    r = np.asarray(rads, dtype=np.float64)
    bb = shapely.bounds(g)
    bb[:, 0] -= r
    bb[:, 1] -= r
    bb[:, 2] += r
    bb[:, 3] += r
    boxes = shapely.box(bb[:, 0], bb[:, 1], bb[:, 2], bb[:, 3])
    tree = shapely.STRtree(boxes)
    pad = float(gap) + float(eps)
    q = shapely.box(bb[:, 0] - pad, bb[:, 1] - pad, bb[:, 2] + pad, bb[:, 3] + pad)

    q_chunk = max(1, min(QUERY_CHUNK_MAX, QUERY_BUDGET_PAIRS // max(1, m)))
    thresh = float(gap) - float(eps)
    cap = None if max_violations is None else max(0, int(max_violations))

    violations = []
    has_any = False
    truncated = False

    for start in range(0, m, q_chunk):
        end = min(m, start + q_chunk)
        local_ii, jj = tree.query(q[start:end], predicate=None)
        if len(local_ii) == 0:
            continue
        ii = local_ii + start
        keep = ii < jj
        ii, jj = ii[keep], jj[keep]
        n_pairs = len(ii)
        if n_pairs == 0:
            continue
        for p0 in range(0, n_pairs, PAIR_CHUNK):
            p1 = min(n_pairs, p0 + PAIR_CHUNK)
            sub_i = ii[p0:p1]
            sub_j = jj[p0:p1]
            d = shapely.distance(g[sub_i], g[sub_j]) - r[sub_i] - r[sub_j]
            bad = d < thresh
            if not np.any(bad):
                continue
            has_any = True
            bi = sub_i[bad]
            bj = sub_j[bad]
            bd = d[bad]
            if fast_fail:
                more_rem = (len(bi) > 1) or (p1 < n_pairs) or (end < m)
                if cap is None or cap > 0:
                    violations.append((int(bi[0]), int(bj[0]), float(bd[0])))
                    truncated = more_rem
                else:
                    truncated = True
                return violations, True, truncated
            for a, b, c in zip(bi, bj, bd):
                if cap is not None and len(violations) >= cap:
                    truncated = True
                    # Nếu cap == 0 hoặc đã chạm cap: đã có ít nhất 1 vi phạm (`has_any=True`), có thể dừng thu thêm
                    # nhưng phải đánh dấu `truncated=True` để caller biết danh sách bị cắt gọn!
                    return violations, True, True
                violations.append((int(a), int(b), float(c)))
    return violations, has_any, truncated


def gap_violations(geoms, rads, gap=GAP, eps=EPS, max_violations=None, fast_fail=False):
    """Mọi cặp (i<j, d) có khoảng cách < gap - eps. Broad-phase AABB thật nới gap+eps theo lô, đối xứng, bất biến thứ tự."""
    violations, _has_any, _trunc = _gap_violations_scan(
        geoms, rads, gap=gap, eps=eps, max_violations=max_violations, fast_fail=fast_fail,
    )
    return violations


def compute_min_gap(geoms, rads, max_search_radius=200.0, max_pairs=120000):
    """Tìm cặp mảnh có khoảng cách Euclid nhỏ nhất trên layout hợp lệ (dùng cho Visual QA & A/B).
    Trả `(min_gap_mm, pair_i, pair_j, min_gap_exact)`.
    `min_gap_exact=True` chỉ khi mọi cặp có khoảng cách `<= min_gap_mm` đều đã được kiểm chứng toàn cục."""
    m = len(geoms)
    if m < 2:
        return None, None, None, True
    g = np.array(geoms, dtype=object)
    r = np.asarray(rads, dtype=np.float64)
    bb = shapely.bounds(g)
    bb[:, 0] -= r
    bb[:, 1] -= r
    bb[:, 2] += r
    bb[:, 3] += r
    boxes = shapely.box(bb[:, 0], bb[:, 1], bb[:, 2], bb[:, 3])
    tree = shapely.STRtree(boxes)
    q_chunk = max(1, min(QUERY_CHUNK_MAX, QUERY_BUDGET_PAIRS // max(1, m)))

    best_d = float("inf")
    best_i = best_j = None
    exact = False

    max_r = max(0.0, float(max_search_radius))
    if max_r <= 0.0:
        return None, None, None, False
    radii = [rv for rv in (2.0, 10.0, 40.0) if rv < max_r] + [max_r]
    for rad in radii:
        q_rad = rad + 1e-9
        q = shapely.box(bb[:, 0] - q_rad, bb[:, 1] - q_rad, bb[:, 2] + q_rad, bb[:, 3] + q_rad)
        checked = 0
        budget_hit = False
        cur_best_d = best_d
        cur_best_i, cur_best_j = best_i, best_j
        for start in range(0, m, q_chunk):
            end = min(m, start + q_chunk)
            local_ii, jj = tree.query(q[start:end], predicate=None)
            if len(local_ii) == 0:
                continue
            ii = local_ii + start
            keep = ii < jj
            ii, jj = ii[keep], jj[keep]
            n_pairs = len(ii)
            if n_pairs == 0:
                continue
            for p0 in range(0, n_pairs, PAIR_CHUNK):
                if checked >= max_pairs:
                    budget_hit = True
                    break
                p1 = min(n_pairs, p0 + min(PAIR_CHUNK, max_pairs - checked))
                sub_i = ii[p0:p1]
                sub_j = jj[p0:p1]
                checked += len(sub_i)
                d = shapely.distance(g[sub_i], g[sub_j]) - r[sub_i] - r[sub_j]
                idx_min = int(np.argmin(d))
                d_val = float(d[idx_min])
                if d_val < cur_best_d:
                    cur_best_d = d_val
                    cur_best_i = int(sub_i[idx_min])
                    cur_best_j = int(sub_j[idx_min])
                # H1: nếu p1 bị cắt ngắn trước n_pairs do chạm max_pairs trên lô cuối -> phải bật budget_hit!
                if p1 < n_pairs and checked >= max_pairs:
                    budget_hit = True
                    break
            if budget_hit:
                break
        best_d, best_i, best_j = cur_best_d, cur_best_i, cur_best_j
        # Nếu không chạm trần ngân sách cặp VÀ tìm được khoảng cách <= bán kính tìm kiếm => cực tiểu toàn cục chính xác!
        if not budget_hit and best_i is not None and best_d <= rad:
            exact = True
            break
        if budget_hit:
            exact = False
            break
    if best_i is None:
        return None, None, None, False
    return max(0.0, best_d), best_i, best_j, exact


def gap_violations_bruteforce(geoms, rads, gap=GAP, eps=EPS):
    """Oracle O(M^2) cho test vi sai."""
    out = []
    for i in range(len(geoms)):
        for j in range(i + 1, len(geoms)):
            d = geoms[i].distance(geoms[j]) - rads[i] - rads[j]
            if d < gap - eps:
                out.append((i, j, d))
    return out


def check(inp, out, spec=None, input_mode="research", max_placements=None,
          include_diagnostics=False, max_diag_violations=200, fast_fail=False):
    """Kiểm một lời giải. inp: dict đầu vào (hoặc spec qua tham số). out: object đã parse.

    Trả dict: valid, n_raw (bộ không vi phạm), n_strict, WA_raw, WA_strict, utilization_strict,
    set_area, errors, bad_sets, upper_bound; thêm khóa tương thích checker cũ: n (= n_raw), WA (= WA_raw), utilization.
    Khi `include_diagnostics=True`: bổ sung `violations` (có cấu trúc + witness p1/p2), `violations_truncated`,
    `min_gap_mm`, `min_gap_exact`, `tightest_pair`.
    """
    spec = spec or validate_input(inp, mode=input_mode)
    L, W, types, A = spec["L"], spec["W"], spec["types"], spec["set_area"]
    errors, bad_sets = [], set()
    diag_violations = [] if include_diagnostics else None
    diag_truncated = False
    incomplete = False
    fatal = False
    min_gap_mm = None
    min_gap_exact = False
    tightest_pair = None

    def _add_diag(kind, indices, set_ids, piece_ids, message, gap_mm=None, p1=None, p2=None):
        nonlocal diag_truncated
        if diag_violations is None:
            return
        cap = None if max_diag_violations is None else max(0, int(max_diag_violations))
        if cap is not None and len(diag_violations) >= cap:
            diag_truncated = True
            return
        diag_violations.append({
            "kind": kind,
            "indices": list(indices),
            "set_ids": list(set_ids),
            "piece_ids": list(piece_ids),
            "gap_mm": gap_mm,
            "p1": p1,
            "p2": p2,
            "message": message,
        })

    def result():
        good = [s for s in by_set if s not in bad_sets] if not fatal else []
        n_raw = len(good)
        valid = (not errors) and (not incomplete)
        n_strict = n_raw if valid else 0
        wa_raw = L * W - n_raw * A
        wa_strict = L * W - n_strict * A
        res = dict(
            valid=valid,
            n_raw=n_raw,
            n_strict=n_strict,
            WA_raw=wa_raw,
            WA_strict=wa_strict,
            utilization_strict=(n_strict * A / (L * W)) if (L * W > 0) else 0.0,
            set_area=A,
            errors=errors,
            bad_sets=sorted(map(str, bad_sets)),
            upper_bound=upper_bound(spec),
            n=n_raw,
            WA=wa_raw,
            utilization=(n_raw * A / (L * W)) if (L * W > 0) else 0.0,
        )
        if incomplete:
            res["incomplete"] = True
        if include_diagnostics:
            res["violations"] = diag_violations
            res["violations_truncated"] = bool(diag_truncated)
            res["min_gap_mm"] = min_gap_mm
            res["min_gap_exact"] = bool(min_gap_exact)
            res["tightest_pair"] = tightest_pair
        return res

    by_set = defaultdict(lambda: defaultdict(int))
    if not isinstance(out, dict) or not isinstance(out.get("placements"), list):
        msg = "đầu ra phải là object có mảng placements"
        errors.append(msg)
        _add_diag("schema", [], [], [], msg)
        fatal = True
        return result()

    placements = out["placements"]
    if max_placements is not None and len(placements) > int(max_placements):
        msg = f"số placement ({len(placements)}) vượt giới hạn kiểm định an toàn ({int(max_placements)})"
        errors.append(msg)
        _add_diag("schema", [], [], [], msg)
        incomplete = True
        fatal = True
        return result()

    geoms, rads, sids, idxs, pids, kinds = [], [], [], [], [], []
    for idx, pl in enumerate(placements):
        if not isinstance(pl, dict):
            msg = f"#{idx}: placement không phải object"
            errors.append(msg)
            _add_diag("schema", [idx], [], [], msg)
            continue
        sid, pid = pl.get("set_id"), pl.get("piece_id")
        if not _is_int(sid) or sid < 0:
            msg = f"#{idx}: set_id phải là số nguyên không âm (nhận {sid!r})"
            errors.append(msg)
            _add_diag("schema", [idx], [repr(sid)], [repr(pid)], msg)
            bad_sets.add(repr(sid))
            sid = repr(sid)
        t = types.get(pid) if isinstance(pid, str) else None
        if t is None:
            msg = f"#{idx}: piece_id không tồn tại: {pid!r}"
            errors.append(msg)
            _add_diag("schema", [idx], [sid], [repr(pid)], msg)
            bad_sets.add(sid)
            continue
        by_set[sid][pid] += 1
        if t["circle"]:
            c = pl.get("center")
            if not (isinstance(c, list) and len(c) == 2 and _is_num(c[0]) and _is_num(c[1])):
                msg = f"#{idx} ({pid}): center thiếu/sai định dạng"
                errors.append(msg)
                _add_diag("schema", [idx], [sid], [pid], msg)
                bad_sets.add(sid)
                continue
            cx, cy = float(c[0]), float(c[1])
            r = t["radius"]
            if cx - r < -EPS or cy - r < -EPS or cx + r > L + EPS or cy + r > W + EPS:
                msg = f"#{idx} (set {sid}, {pid}): ra ngoài tấm vải"
                errors.append(msg)
                _add_diag("bounds", [idx], [sid], [pid], msg, p1=[round(cx, 6), round(cy, 6)])
                bad_sets.add(sid)
            geoms.append(Point(cx, cy))
            rads.append(r)
            kinds.append("c")
        else:
            v = pl.get("vertices")
            if not (isinstance(v, list) and len(v) == len(t["verts"]) and all(
                    isinstance(a, list) and len(a) == 2 and _is_num(a[0]) and _is_num(a[1]) for a in v)):
                msg = f"#{idx} (set {sid}, {pid}): vertices thiếu/sai số đỉnh/sai định dạng"
                errors.append(msg)
                _add_diag("schema", [idx], [sid], [pid], msg)
                bad_sets.add(sid)
                continue
            fitted, dev = fit_rigid(t["verts"], v)
            if not dev <= EPS:
                msg = f"#{idx} (set {sid}, {pid}): không phải bản xoay+dời (lệch {dev:.3g} mm)"
                errors.append(msg)
                _add_diag("rigid", [idx], [sid], [pid], msg)
                bad_sets.add(sid)
                continue
            if (fitted[:, 0].min() < -EPS or fitted[:, 1].min() < -EPS
                    or fitted[:, 0].max() > L + EPS or fitted[:, 1].max() > W + EPS):
                msg = f"#{idx} (set {sid}, {pid}): ra ngoài tấm vải"
                errors.append(msg)
                cx_b = float(fitted[:, 0].mean())
                cy_b = float(fitted[:, 1].mean())
                _add_diag("bounds", [idx], [sid], [pid], msg, p1=[round(cx_b, 6), round(cy_b, 6)])
                bad_sets.add(sid)
            geoms.append(Polygon(fitted))
            rads.append(0.0)
            kinds.append("p")
        sids.append(sid)
        idxs.append(idx)
        pids.append(pid)

    for sid, cnt in by_set.items():
        for pid, t in types.items():
            if cnt.get(pid, 0) != t["qty"]:
                msg = f"set {sid}: {pid} có {cnt.get(pid, 0)}/{t['qty']} mảnh"
                errors.append(msg)
                _add_diag("incomplete", [], [sid], [pid], msg)
                bad_sets.add(sid)
                break

    # Nếu `include_diagnostics=False` và `fast_fail=False`, quét toàn bộ lỗi khe (tương thích ngược 100%).
    # Nếu `include_diagnostics=True`, giới hạn số lỗi khe lưu chi tiết theo `max_diag_violations`,
    # nhưng khi bị cắt gọn vẫn bảo đảm `valid=False` (`errors` không rỗng) và gắn cờ `violations_truncated=True`.
    gap_cap = max_diag_violations if include_diagnostics else None
    g_viols, g_has_any, g_trunc = _gap_violations_scan(
        geoms, rads, gap=GAP, eps=EPS, max_violations=gap_cap, fast_fail=fast_fail,
    )
    if g_trunc:
        diag_truncated = True
    if g_has_any and not g_viols:
        # Ví dụ `max_diag_violations == 0` mà có vi phạm khe -> vẫn phải ghi nhận lỗi để `valid=False`!
        errors.append(f"phát hiện vi phạm khe < {GAP} mm (đã ẩn chi tiết theo giới hạn hiển thị)")
        fatal = True
    for i, j, d in g_viols:
        gap_val = max(float(d), 0.0)
        msg = f"#{idxs[i]} (set {sids[i]}) và #{idxs[j]} (set {sids[j]}): cách {gap_val:.9f} mm < {GAP} mm"
        errors.append(msg)
        bad_sets.add(sids[i])
        bad_sets.add(sids[j])
        if include_diagnostics:
            p1, p2 = _witness_points(geoms[i], rads[i], geoms[j], rads[j])
            _add_diag("gap", [idxs[i], idxs[j]], [sids[i], sids[j]], [pids[i], pids[j]], msg,
                      gap_mm=round(gap_val, 6), p1=p1, p2=p2)
    if g_trunc:
        # M4: khi danh sách lỗi bị cắt gọn (hoặc fast_fail dừng sớm), không thể khẳng định các bộ còn lại vô lỗi -> fatal=True (n_raw=0)
        fatal = True
        errors.append(f"còn thêm vi phạm khe chưa liệt kê hết (giới hạn {gap_cap})")

    dropped_geom = (len(geoms) != len(placements))
    if include_diagnostics and len(geoms) < 2:
        min_gap_exact = (not dropped_geom) and (not errors)
    elif include_diagnostics and len(geoms) >= 2:
        if g_viols:
            # Khi đã có lỗi khe, cặp chặt nhất chính là lỗi khe có d nhỏ nhất đã tìm được (H2 + L2 + L3)
            i_m, j_m, d_m = min(g_viols, key=lambda t: t[2])
            min_gap_mm = round(max(0.0, float(d_m)), 6)
            min_gap_exact = (not g_trunc) and (not fast_fail) and (not dropped_geom)
            p1, p2 = _witness_points(geoms[i_m], rads[i_m], geoms[j_m], rads[j_m])
            tightest_pair = {
                "indices": [idxs[i_m], idxs[j_m]],
                "set_ids": [sids[i_m], sids[j_m]],
                "piece_ids": [pids[i_m], pids[j_m]],
                "gap_mm": min_gap_mm,
                "p1": p1,
                "p2": p2,
            }
        elif not g_has_any:
            mg, i_m, j_m, is_ex = compute_min_gap(geoms, rads)
            min_gap_mm = None if mg is None else round(float(mg), 6)
            min_gap_exact = bool(is_ex) and (not dropped_geom)
            if i_m is not None and j_m is not None:
                p1, p2 = _witness_points(geoms[i_m], rads[i_m], geoms[j_m], rads[j_m])
                tightest_pair = {
                    "indices": [idxs[i_m], idxs[j_m]],
                    "set_ids": [sids[i_m], sids[j_m]],
                    "piece_ids": [pids[i_m], pids[j_m]],
                    "gap_mm": min_gap_mm,
                    "p1": p1,
                    "p2": p2,
                }
    return result()


def score_output(inp, out_path, timed_out=False, input_mode="research"):
    """Chấm một file đầu ra đã serialize (đọc lại từ đĩa, JSON chặt). Thiếu file/parse lỗi/timeout => strict WA = L*W."""
    t0 = time.perf_counter()
    spec = validate_input(inp, mode=input_mode)
    L, W = spec["L"], spec["W"]
    base = dict(valid=False, n_raw=0, n_strict=0, WA_raw=L * W, WA_strict=L * W, utilization_strict=0.0,
                set_area=spec["set_area"], upper_bound=upper_bound(spec), errors=[])
    if out_path is None:
        base["errors"] = ["thiếu file đầu ra"]
    else:
        try:
            with open(out_path, encoding="utf-8") as f:
                out = load_json_strict(f.read())
            base = check(inp, out, spec)
        except Exception as e:  # parse lỗi = không hợp lệ, không nuốt im lặng
            base["errors"] = [f"không đọc được đầu ra: {type(e).__name__}: {e}"]
    if timed_out:
        base = dict(base, valid=False, n_strict=0, WA_strict=L * W, utilization_strict=0.0,
                    errors=["quá giờ"] + base["errors"])
    base["validate_s"] = time.perf_counter() - t0
    return base


if __name__ == "__main__":
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    with open(sys.argv[1], encoding="utf-8") as f:
        inp = load_json_strict(f.read())
    res = score_output(inp, sys.argv[2])
    print(json.dumps({k: v for k, v in res.items() if k not in ("errors", "bad_sets")}, ensure_ascii=False))
    for e in res["errors"][:30]:
        print(" -", e)
    sys.exit(0 if res["valid"] else 1)
