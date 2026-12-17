"""Bộ giải lai cấu trúc hình học thuần túy (Pillar 2 — hoàn toàn không phụ thuộc ID/tên file/hash).

Bổ sung các nhánh dựng nghiệm giải tích/hình học chính xác cho các lớp bài toán hợp lệ NGOÀI phân phối train
mà lõi xấp xỉ `sparrow` (proxy 64-giác cho hình tròn, đệm biên `-0,004 mm`, trần `MAX_ITEMS=3000`) xử lý yếu:
  1. Hình tròn đồng nhất (`len(pieces) == 1`, `circle=True`): lưới chữ nhật + lưới lục giác/tam giác so le
     (thử cả hai chiều trục `L×W` và `W×L`, cả khe `GAP+1e-4` lẫn `GAP=1.0`), xử lý tối ưu `r=750` (3 bộ)
     và cấp nghiệm hợp lệ nhanh cho hình tròn nhỏ `r=1 mm` trong trần bộ nhớ an toàn `MAX_GEO_PLACEMENTS = 15_000`.
  2. Hình chữ nhật đồng nhất (`len(pieces) == 1`, đa giác đúng 4 góc vuông sau rút gọn đỉnh thẳng hàng):
     lát 1 hướng `0°/90°` + lát 2 khối guillotine hỗn hợp (cả 2 trục cắt), dùng phép quay trực giao chính xác
     cho bội 90° và xác minh sau làm tròn 9 chữ số thập phân giống `solver.dump()`.
  3. Đa giác đơn loại sát biên (`exact-fit` / `tight-fit`, `len(pieces) == 1`): đặt trực tiếp khi đa giác vừa khít
     `[0, L] × [0, W]` ở góc `0°/90°/180°/270°` hoặc góc MRR nhưng vượt ngưỡng `W - 0,004 mm` của `wall_reclaim`.

Trên toàn bộ 1.000 file train nhiều loại mảnh (`len(pieces) >= 6`), `try_solve()` thoát trong `< 0,05 ms` (`return None`).
Mọi lời giải sinh ra đều được lượng tử hóa 9 chữ số thập phân (round-trip giống `dump`) và kiểm định strict bằng `validator.check()`.
"""
import json
import math
import os
import subprocess
import sys
import tempfile
import time

import numpy as np
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
import validator

GAP = validator.GAP
EPS = validator.EPS
MAX_GEO_PLACEMENTS = 15_000
MAX_GEO_POLY_PLACEMENTS = 4_000
MAX_GEO_VERTICES = 32_000
MAX_GEO_JSON_BYTES = 4_000_000


def _json_cap_sets(pid, qty, n_verts):
    """Trần số bộ theo dung lượng byte JSON đầu ra (H1: chặn bom khuếch đại `piece['id']` siêu dài tới 15.000×)."""
    if qty <= 0:
        return 0
    try:
        pid_bytes = len(json.dumps(str(pid), ensure_ascii=True).encode("ascii"))
    except Exception:
        return 0
    per_item = pid_bytes + 64 + 34 * max(0, int(n_verts))
    return max(0, (MAX_GEO_JSON_BYTES // per_item) // int(qty))


def _poly_cap_sets(qty, n_verts, pid=""):
    """Trần số bộ cho đa giác theo số placement, tổng số đỉnh và dung lượng byte JSON đầu ra."""
    if qty <= 0 or n_verts <= 0 or n_verts > MAX_GEO_VERTICES:
        return 0
    return min(MAX_GEO_POLY_PLACEMENTS // qty, (MAX_GEO_VERTICES // n_verts) // qty, _json_cap_sets(pid, qty, n_verts))


def _q9(x):
    """Lượng tử hóa 9 chữ số thập phân khớp chính xác định dạng `solver.dump()`."""
    return float(f"{float(x):.9f}")


def _fit_count_1d(span, item_len, g):
    """Số lượng bản sao kích thước `item_len` xếp được trên đoạn `span` với khe `g` (1 bản sao cần 0 khe)."""
    if item_len <= 0.0 or item_len > span + 1e-7:
        return 0
    return 1 + int(math.floor((max(0.0, span - item_len) + 1e-9) / (item_len + g)))


def _area_proven_optimal(spec, n_strict):
    """Kiểm tra chặt chẽ `n_strict` đã đạt cận trên diện tích bảo thủ (không thể xếp thêm 1 bộ theo bảo toàn diện tích)."""
    if n_strict <= 0 or spec["set_area"] <= 0.0:
        return False
    ub = validator.upper_bound(spec)
    if n_strict > ub:
        return False
    rem_area = spec["L"] * spec["W"] - n_strict * spec["set_area"]
    # Yêu cầu phần diện tích còn lại nhỏ hơn hẳn 1 bộ (trừ biên bảo thủ 1e-6 * A_set chống sai số float)
    return (n_strict == ub) and (rem_area < spec["set_area"] * (1.0 - 1e-6))


def _circle_1d_proven_optimal(L, W, r, qty, n_strict):
    """Chứng minh tối ưu 1D chặt chẽ khi hình tròn gần chạm 2 mép theo trục W (`2*r >= W - EPS`) hoặc trục L:
    mọi tâm bị kẹp trong băng rộng `<= 3*EPS` nên không thể xếp so le theo chiều dọc."""
    if n_strict <= 0:
        return False
    if 2.0 * r >= W - EPS:
        ux = L - 2.0 * r
        if ux < -2.0 * EPS:
            return False
        max_c = 1 + int(math.floor((max(0.0, ux) + 2.0 * EPS) / (2.0 * r + GAP - 2.0 * EPS)))
        return n_strict >= (max_c // qty)
    if 2.0 * r >= L - EPS:
        uy = W - 2.0 * r
        if uy < -2.0 * EPS:
            return False
        max_c = 1 + int(math.floor((max(0.0, uy) + 2.0 * EPS) / (2.0 * r + GAP - 2.0 * EPS)))
        return n_strict >= (max_c // qty)
    return False


def _circle_hex_count(ux, uy, d, start_shifted):
    """Đếm O(1) số hình tròn đặt được bằng lưới tam giác/lục giác so le trên vùng tâm `[0, ux] × [0, uy]`."""
    if ux < -1e-7 or uy < -1e-7:
        return 0, 0, 0, 0.0
    ux_c = max(0.0, ux)
    uy_c = max(0.0, uy)
    dy = d * math.sqrt(3.0) * 0.5
    # Nới nhẹ dy thêm 1e-9 để bảo đảm (d/2)^2 + dy^2 >= d^2 sau lượng tử hóa float
    if dy > 0.0:
        dy = max(dy, math.sqrt(max(0.0, d * d - 0.25 * d * d)) + 1e-9)
    n_rows = 1 + int(math.floor((uy_c + 1e-9) / dy))
    nx0 = 1 + int(math.floor((ux_c + 1e-9) / d))
    nx1 = (1 + int(math.floor((ux_c - 0.5 * d + 1e-9) / d))) if (ux_c + 1e-9 >= 0.5 * d) else 0
    if start_shifted:
        r_shift = (n_rows + 1) // 2
        r_plain = n_rows // 2
    else:
        r_plain = (n_rows + 1) // 2
        r_shift = n_rows // 2
    return r_plain * nx0 + r_shift * nx1, n_rows, (nx0, nx1), dy


def _materialize_circle_candidate(cand, pid, r, qty, max_count, deadline=None):
    """Sinh danh sách placement hình tròn làm tròn 9 chữ số thập phân từ cấu hình thắng (có kiểm deadline)."""
    kind, g_val, transpose, start_shifted, params = cand
    coords = []
    if kind == "rect":
        nx, ny, d = params
        for iy in range(ny):
            y = r + iy * d
            for ix in range(nx):
                x = r + ix * d
                coords.append((y, x) if transpose else (x, y))
                if len(coords) >= max_count:
                    break
            if len(coords) >= max_count:
                break
    else:
        n_rows, nx0, nx1, d, dy = params
        for iy in range(n_rows):
            y = r + iy * dy
            shifted = ((iy % 2) == 0) if start_shifted else ((iy % 2) == 1)
            nx = nx1 if shifted else nx0
            x0 = r + (0.5 * d if shifted else 0.0)
            for ix in range(nx):
                x = x0 + ix * d
                coords.append((y, x) if transpose else (x, y))
                if len(coords) >= max_count:
                    break
            if len(coords) >= max_count:
                break

    n_sets = len(coords) // qty
    placements = []
    for k in range(n_sets * qty):
        if deadline is not None and (k & 511) == 0 and time.monotonic() >= deadline:
            return None
        cx, cy = coords[k]
        placements.append({
            "set_id": (k // qty) + 1,
            "piece_id": pid,
            "center": [_q9(cx), _q9(cy)],
        })
    return {"placements": placements}


def _solve_homogeneous_circles(inp, spec, p, deadline):
    """Giải giải tích lớp bài toán chỉ có 1 loại hình tròn (tính công thức O(1) trước, chỉ materialize ứng viên tốt nhất)."""
    L, W = spec["L"], spec["W"]
    pid = p["id"]
    r = float(p["radius"])
    qty = int(p["quantity"])
    if 2.0 * r > L + 1e-7 or 2.0 * r > W + 1e-7:
        return None

    cap_sets = min(MAX_GEO_PLACEMENTS // qty, _json_cap_sets(pid, qty, 0))
    if cap_sets <= 0:
        return None
    max_mat = cap_sets * qty

    # Thử ưu tiên khe an toàn `GAP + 1e-4` trước, rồi mới tới `GAP` chính xác (chỉ chọn `GAP` nếu tăng thêm bộ!)
    candidates = []
    for gap_rank, g_val in enumerate((GAP + 1e-4, GAP)):
        d = 2.0 * r + g_val
        ux, uy = max(0.0, L - 2.0 * r), max(0.0, W - 2.0 * r)
        # 1) Lưới chữ nhật
        nx = 1 + int(math.floor((ux + 1e-9) / d))
        ny = 1 + int(math.floor((uy + 1e-9) / d))
        cnt_rect = nx * ny
        candidates.append((min(cnt_rect, max_mat) // qty, -gap_rank, cnt_rect, ("rect", g_val, False, False, (nx, ny, d))))
        # 2) Lưới lục giác theo L và chuyển vị theo W
        for transpose, (a_u, b_u) in ((False, (ux, uy)), (True, (uy, ux))):
            for shifted in (False, True):
                cnt_h, n_rows, (nx0, nx1), dy = _circle_hex_count(a_u, b_u, d, shifted)
                if cnt_h > 0:
                    candidates.append((min(cnt_h, max_mat) // qty, -gap_rank, cnt_h, ("hex", g_val, transpose, shifted, (n_rows, nx0, nx1, d, dy))))

    candidates.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    # Thử lần lượt các ứng viên tốt nhất khi còn ngân sách deadline (L3: tối đa 10 cấu hình)
    tried = set()
    for sets_est, _gr, raw_cnt, cand in candidates:
        if sets_est <= 0:
            continue
        if deadline is not None and time.monotonic() >= deadline:
            break
        key = (cand[0], cand[1], cand[2], cand[3])
        if key in tried:
            continue
        tried.add(key)
        out = _materialize_circle_candidate(cand, pid, r, qty, sets_est * qty, deadline=deadline)
        if out is None or (deadline is not None and time.monotonic() >= deadline):
            break
        rep = validator.check(inp, out, spec=spec, fast_fail=True)
        if rep["valid"] and rep["n_strict"] > 0:
            if deadline is not None and time.monotonic() >= deadline:
                break
            raw_json = json.dumps(out, separators=(",", ":"), allow_nan=False)
            if deadline is not None and time.monotonic() >= deadline:
                break
            if len(raw_json.encode("utf-8")) > MAX_GEO_JSON_BYTES:
                continue
            n_s = int(rep["n_strict"])
            hit_cap = raw_cnt > max_mat
            proven = _area_proven_optimal(spec, n_s) or _circle_1d_proven_optimal(L, W, r, qty, n_s)
            return {
                "out": out,
                "raw_json": raw_json,
                "n_strict": n_s,
                "check": rep,
                "family": "homogeneous_circles",
                "proven_optimal": proven,
                "hit_cap": hit_cap,
            }
    return None


def _clean_polygon_corners(va):
    """Loại đỉnh trùng liên tiếp và đỉnh thẳng hàng (giữ nguyên thứ tự CCW) để nhận diện hình chữ nhật chính xác."""
    pts = []
    for x, y in va:
        if not pts or math.hypot(x - pts[-1][0], y - pts[-1][1]) > 1e-9:
            pts.append((float(x), float(y)))
    if len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-9:
        pts.pop()
    m = len(pts)
    if m < 3:
        return pts
    clean = []
    for i in range(m):
        x0, y0 = pts[(i - 1) % m]
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % m]
        dx1, dy1 = x1 - x0, y1 - y0
        dx2, dy2 = x2 - x1, y2 - y1
        l1 = math.hypot(dx1, dy1)
        l2 = math.hypot(dx2, dy2)
        if l1 <= 1e-12 or l2 <= 1e-12:
            continue
        cross = dx1 * dy2 - dy1 * dx2
        dot = dx1 * dx2 + dy1 * dy2
        if abs(cross) <= 1e-9 * l1 * l2 and dot > 0.0:
            continue
        clean.append((x1, y1))
    return clean


def _detect_exact_rectangle(va):
    """Kiểm tra đa giác có phải hình chữ nhật chính xác không.
    Nếu đúng, trả `(a, b, base_angle_rad, ortho_k)` sao cho xoay góc `base_angle_rad` đưa cạnh đầu tiên lên `+x`
    với kích thước trục `(a, b)` (`ortho_k in {0,1,2,3}` nếu bội 90° chính xác, ngược lại `None`)."""
    corners = _clean_polygon_corners(va)
    if len(corners) != 4:
        return None
    edges = []
    lens = []
    for i in range(4):
        x0, y0 = corners[i]
        x1, y1 = corners[(i + 1) % 4]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln <= 1e-9:
            return None
        edges.append((dx, dy))
        lens.append(ln)
    if abs(lens[0] - lens[2]) > 1e-6 * max(1.0, lens[0]) or abs(lens[1] - lens[3]) > 1e-6 * max(1.0, lens[1]):
        return None
    for i in range(4):
        e1 = edges[i]
        e2 = edges[(i + 1) % 4]
        dot = e1[0] * e2[0] + e1[1] * e2[1]
        if abs(dot) > 1e-6 * lens[i] * lens[(i + 1) % 4]:
            return None
    ang = -math.atan2(edges[0][1], edges[0][0])
    # Nhận diện góc trực giao bội 90° để tránh hoàn toàn sai số sin/cos!
    deg = math.degrees(ang) % 360.0
    ortho_k = None
    for k in range(4):
        d_err = min(abs(deg - 90.0 * k), abs(deg - 90.0 * k - 360.0), abs(deg - 90.0 * k + 360.0))
        if d_err < 1e-7:
            ortho_k = k
            ang = math.radians(90.0 * k)
            break
    return float(lens[0]), float(lens[1]), float(ang), ortho_k


def _rotate_verts(va, angle_rad, ortho_k=None):
    """Phép quay cứng chính xác quanh đỉnh gốc cục bộ `va[0]` (M5: dịch về gốc trước khi nhân sin/cos
    để tránh triệt tiêu số học khi tọa độ lệch 1e11; dùng ma trận nguyên cho bội 90°)."""
    shifted = np.asarray(va, dtype=np.float64) - np.asarray(va[0], dtype=np.float64)
    if ortho_k is not None:
        k = int(ortho_k) % 4
        if k == 0:
            return shifted.copy()
        if k == 1:
            return np.column_stack([-shifted[:, 1], shifted[:, 0]])
        if k == 2:
            return np.column_stack([-shifted[:, 0], -shifted[:, 1]])
        return np.column_stack([shifted[:, 1], -shifted[:, 0]])
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    return np.column_stack([c * shifted[:, 0] - s * shifted[:, 1], s * shifted[:, 0] + c * shifted[:, 1]])


def _rect_two_block_best(L, W, a, b, g):
    """Tìm phương án lát hình chữ nhật tốt nhất trong 6 cấu trúc (thuần 0°, thuần 90°, và 4 kiểu chia 2 khối guillotine)."""
    best = (0, None)
    # Pure 0° and 90°
    nx0, ny0 = _fit_count_1d(L, a, g), _fit_count_1d(W, b, g)
    if nx0 * ny0 > best[0]:
        best = (nx0 * ny0, ("pure", 0, nx0, ny0, a, b, g))
    nx1, ny1 = _fit_count_1d(L, b, g), _fit_count_1d(W, a, g)
    if nx1 * ny1 > best[0]:
        best = (nx1 * ny1, ("pure", 1, nx1, ny1, b, a, g))

    # 2-block guillotine splits along L: k columns of oriA + remainder columns of oriB
    for oriA, (wA, hA), oriB, (wB, hB) in (
        (0, (a, b), 1, (b, a)),
        (1, (b, a), 0, (a, b)),
    ):
        max_k = _fit_count_1d(L, wA, g)
        nyA = _fit_count_1d(W, hA, g)
        nyB = _fit_count_1d(W, hB, g)
        if nyA == 0 or nyB == 0 or max_k <= 0:
            continue
        step = max(1, max_k // 2000)
        for k in range(1, max_k + 1, step):
            used_x = k * wA + (k - 1) * g
            rem_x = L - used_x - g
            nxB = _fit_count_1d(rem_x, wB, g) if rem_x >= wB - 1e-7 else 0
            tot = k * nyA + nxB * nyB
            if tot > best[0]:
                best = (tot, ("split_x", oriA, k, nyA, wA, hA, oriB, nxB, nyB, wB, hB, used_x + g, g))

    # 2-block guillotine splits along W: k rows of oriA + remainder rows of oriB
    for oriA, (wA, hA), oriB, (wB, hB) in (
        (0, (a, b), 1, (b, a)),
        (1, (b, a), 0, (a, b)),
    ):
        max_k = _fit_count_1d(W, hA, g)
        nxA = _fit_count_1d(L, wA, g)
        nxB = _fit_count_1d(L, wB, g)
        if nxA == 0 or nxB == 0 or max_k <= 0:
            continue
        step = max(1, max_k // 2000)
        for k in range(1, max_k + 1, step):
            used_y = k * hA + (k - 1) * g
            rem_y = W - used_y - g
            nyB = _fit_count_1d(rem_y, hB, g) if rem_y >= hB - 1e-7 else 0
            tot = nxA * k + nxB * nyB
            if tot > best[0]:
                best = (tot, ("split_y", oriA, nxA, k, wA, hA, oriB, nxB, nyB, wB, hB, used_y + g, g))
    return best


def _materialize_poly_tiling(plan, pid, qty, v0_norm, v1_norm, max_count, deadline=None):
    """Sinh danh sách placement đa giác làm tròn 9 chữ số từ phương án lát 1/2 khối (có kiểm deadline)."""
    kind = plan[0]
    items = []  # (ori_idx, x_offset, y_offset)
    if kind == "pure":
        _, ori, nx, ny, w, h, g = plan
        for iy in range(ny):
            y = iy * (h + g)
            for ix in range(nx):
                items.append((ori, ix * (w + g), y))
                if len(items) >= max_count:
                    break
            if len(items) >= max_count:
                break
    elif kind == "split_x":
        _, oriA, nxA, nyA, wA, hA, oriB, nxB, nyB, wB, hB, x_off, g = plan
        for iy in range(nyA):
            y = iy * (hA + g)
            for ix in range(nxA):
                items.append((oriA, ix * (wA + g), y))
                if len(items) >= max_count:
                    break
            if len(items) >= max_count:
                break
        if len(items) < max_count:
            for iy in range(nyB):
                y = iy * (hB + g)
                for ix in range(nxB):
                    items.append((oriB, x_off + ix * (wB + g), y))
                    if len(items) >= max_count:
                        break
                if len(items) >= max_count:
                    break
    else:  # split_y
        _, oriA, nxA, nyA, wA, hA, oriB, nxB, nyB, wB, hB, y_off, g = plan
        for iy in range(nyA):
            y = iy * (hA + g)
            for ix in range(nxA):
                items.append((oriA, ix * (wA + g), y))
                if len(items) >= max_count:
                    break
            if len(items) >= max_count:
                break
        if len(items) < max_count:
            for iy in range(nyB):
                y = y_off + iy * (hB + g)
                for ix in range(nxB):
                    items.append((oriB, ix * (wB + g), y))
                    if len(items) >= max_count:
                        break
                if len(items) >= max_count:
                    break

    n_sets = len(items) // qty
    bases = (v0_norm, v1_norm)
    placements = []
    for k in range(n_sets * qty):
        if deadline is not None and (k & 127) == 0 and time.monotonic() >= deadline:
            return None
        ori, ox, oy = items[k]
        base = bases[ori]
        verts = [[_q9(pt[0] + ox), _q9(pt[1] + oy)] for pt in base]
        placements.append({
            "set_id": (k // qty) + 1,
            "piece_id": pid,
            "vertices": verts,
        })
    return {"placements": placements}


def _solve_homogeneous_rectangle(inp, spec, p, va, rect_info, deadline):
    """Giải giải tích lớp bài toán chỉ có 1 loại hình chữ nhật (thử cả `GAP+1e-4` lẫn `GAP=1.0`)."""
    L, W = spec["L"], spec["W"]
    pid = p["id"]
    qty = int(p["quantity"])
    a, b, base_ang, ortho_k = rect_info

    cap_sets = _poly_cap_sets(qty, len(va), pid=pid)
    if cap_sets <= 0:
        return None
    max_mat = cap_sets * qty

    # Hai đa giác cơ sở đã xoay chuẩn về [0, a]×[0, b] và [0, b]×[0, a] bằng phép quay cứng chính xác
    v0 = _rotate_verts(va, base_ang, ortho_k=ortho_k)
    v0[:, 0] -= float(v0[:, 0].min())
    v0[:, 1] -= float(v0[:, 1].min())
    if ortho_k is not None:
        v1 = _rotate_verts(va, base_ang + math.pi * 0.5, ortho_k=(ortho_k + 1) % 4)
    else:
        v1 = _rotate_verts(va, base_ang + math.pi * 0.5, ortho_k=None)
    v1[:, 0] -= float(v1[:, 0].min())
    v1[:, 1] -= float(v1[:, 1].min())
    a0 = float(v0[:, 0].max())
    b0 = float(v0[:, 1].max())

    scored = []
    for gap_rank, g_val in enumerate((GAP + 1e-4, GAP)):
        tot, plan = _rect_two_block_best(L, W, a0, b0, g_val)
        if tot > 0 and plan is not None:
            scored.append((min(tot, max_mat) // qty, -gap_rank, tot, plan))

    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    for sets_est, _gr, raw_cnt, plan in scored:
        if sets_est <= 0:
            continue
        if deadline is not None and time.monotonic() >= deadline:
            break
        out = _materialize_poly_tiling(plan, pid, qty, v0, v1, sets_est * qty, deadline=deadline)
        if out is None or (deadline is not None and time.monotonic() >= deadline):
            break
        rep = validator.check(inp, out, spec=spec, fast_fail=True)
        if rep["valid"] and rep["n_strict"] > 0:
            if deadline is not None and time.monotonic() >= deadline:
                break
            raw_json = json.dumps(out, separators=(",", ":"), allow_nan=False)
            if deadline is not None and time.monotonic() >= deadline:
                break
            if len(raw_json.encode("utf-8")) > MAX_GEO_JSON_BYTES:
                continue
            n_s = int(rep["n_strict"])
            return {
                "out": out,
                "raw_json": raw_json,
                "n_strict": n_s,
                "check": rep,
                "family": "homogeneous_rectangle",
                "proven_optimal": _area_proven_optimal(spec, n_s),
                "hit_cap": raw_cnt > max_mat,
            }
    return None


def _solve_tight_fit_polygon(inp, spec, p, va, deadline):
    """Giải nhanh ca 1 loại đa giác bất kỳ sát biên (vd. vượt ngưỡng `W - 0,004 mm` của `wall_reclaim`).
    Chỉ kích hoạt khi có góc xoay (`0/90/180/270°` hoặc góc MRR) vừa `[0, L] × [0, W]` với biên sát `<= 0,02 mm`."""
    L, W = spec["L"], spec["W"]
    pid = p["id"]
    qty = int(p["quantity"])
    cap_sets = _poly_cap_sets(qty, len(va), pid=pid)
    if cap_sets <= 0:
        return None
    max_mat = cap_sets * qty

    # Gom các góc trực giao chính xác + góc MRR (L3: dịch về `va[0]` trước MRR để bất biến ở tọa độ ±1e8)
    angles = [(math.radians(90.0 * k), k) for k in range(4)]
    try:
        from shapely.geometry import Polygon
        mrr = Polygon(va - va[0]).minimum_rotated_rectangle
        mc = list(mrr.exterior.coords)
        if len(mc) >= 3:
            ang_mrr = -math.atan2(mc[1][1] - mc[0][1], mc[1][0] - mc[0][0])
            for k in range(4):
                angles.append((ang_mrr + k * math.pi * 0.5, None))
    except Exception:
        pass

    scored = []
    for ang, ok in angles:
        vr = _rotate_verts(va, ang, ortho_k=ok)
        vr[:, 0] -= float(vr[:, 0].min())
        vr[:, 1] -= float(vr[:, 1].min())
        sx = float(vr[:, 0].max())
        sy = float(vr[:, 1].max())
        if sx > L + 1e-7 or sy > W + 1e-7:
            continue
        # Chỉ xử lý lớp sát biên (nơi `wall_reclaim` `-0.004 mm` dễ loại oan)
        if not (sy > W - 0.02 or sx > L - 0.02):
            continue
        for gap_rank, g_val in enumerate((GAP + 1e-4, GAP)):
            nx = _fit_count_1d(L, sx, g_val)
            ny = _fit_count_1d(W, sy, g_val)
            tot = nx * ny
            if tot >= qty:
                scored.append((min(tot, max_mat) // qty, -gap_rank, tot, ("pure", 0, nx, ny, sx, sy, g_val), vr))

    if not scored:
        return None
    scored.sort(key=lambda t: (t[0], t[1], t[2]), reverse=True)
    for sets_est, _gr, raw_cnt, plan, vr in scored[:3]:
        if deadline is not None and time.monotonic() >= deadline:
            break
        out = _materialize_poly_tiling(plan, pid, qty, vr, vr, sets_est * qty, deadline=deadline)
        if out is None or (deadline is not None and time.monotonic() >= deadline):
            break
        rep = validator.check(inp, out, spec=spec, fast_fail=True)
        if rep["valid"] and rep["n_strict"] > 0:
            if deadline is not None and time.monotonic() >= deadline:
                break
            raw_json = json.dumps(out, separators=(",", ":"), allow_nan=False)
            if deadline is not None and time.monotonic() >= deadline:
                break
            if len(raw_json.encode("utf-8")) > MAX_GEO_JSON_BYTES:
                continue
            n_s = int(rep["n_strict"])
            return {
                "out": out,
                "raw_json": raw_json,
                "n_strict": n_s,
                "check": rep,
                "family": "tight_fit_polygon",
                "proven_optimal": _area_proven_optimal(spec, n_s),
                "hit_cap": raw_cnt > max_mat,
            }
    return None


def is_fast_inprocess_safe(inp):
    """Kiểm tra O(1) liệu đầu vào 1 loại mảnh có đủ nhỏ & sạch để chạy `try_solve` in-process (< 20 ms)
    hay cần cô lập trong tiến trình con có thể kill cứng tại `deadline` (C1)."""
    try:
        if not isinstance(inp, dict):
            return False
        pieces = inp.get("pieces")
        if not isinstance(pieces, list) or len(pieces) != 1:
            return False
        L, W = inp.get("L"), inp.get("W")
        if not (validator._is_num(L) and validator._is_num(W)):
            return False
        Lf, Wf = float(L), float(W)
        if not (0.0 < Lf <= 1e7 and 0.0 < Wf <= 1e7):
            return False
        area_plate = Lf * Wf
        p = pieces[0]
        if not isinstance(p, dict):
            return False
        pid = p.get("id")
        if not isinstance(pid, str) or len(pid) == 0 or len(pid) > 256 or len(json.dumps(pid, ensure_ascii=True)) > 258:
            return False
        qty = p.get("quantity")
        if not (validator._is_int(qty) and 1 <= qty <= 40):
            return False
        if "radius" in p and "vertices" not in p:
            r = p["radius"]
            if not (validator._is_num(r) and float(r) >= 1.0):
                return False
            rf = float(r)
            est = area_plate / (math.pi * rf * rf)
            return est <= 1500.0
        vs = p.get("vertices")
        if not (isinstance(vs, list) and 3 <= len(vs) <= 64):
            return False
        xs, ys = [], []
        for pt in vs:
            if not (isinstance(pt, list) and len(pt) == 2 and validator._is_num(pt[0]) and validator._is_num(pt[1])):
                return False
            xf, yf = float(pt[0]), float(pt[1])
            if abs(xf) > 1e8 or abs(yf) > 1e8:
                return False
            xs.append(xf)
            ys.append(yf)
        bw = max(xs) - min(xs)
        bh = max(ys) - min(ys)
        if bw <= 1e-6 or bh <= 1e-6:
            return False
        # H2: dùng diện tích shoelace bất biến xoay & tịnh tiến (không dùng AABB `bw*bh`, tránh bypass bằng mảnh mảnh xoay 45°)
        x0, y0 = xs[0], ys[0]
        nv = len(xs)
        acc = 0.0
        for i in range(nv):
            j = (i + 1) % nv
            acc += (xs[i] - x0) * (ys[j] - y0) - (xs[j] - x0) * (ys[i] - y0)
        est_area = max(abs(acc) * 0.5, 1e-6)
        est_cnt = min(MAX_GEO_POLY_PLACEMENTS, area_plate / est_area)
        return (est_cnt * nv) <= 2000.0
    except Exception:
        return False


def _run_worker_cli():
    """Điểm vào tiến trình con độc lập cho `try_solve_bounded` (tránh `mp.spawn` nạp lại `solver.py`/`scipy` trên Windows)."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        budget_s = float(sys.argv[2]) if len(sys.argv) >= 3 else 5.0
        if not math.isfinite(budget_s) or budget_s < 0.0:
            return 0
        raw_in = sys.stdin.buffer.read(5_000_001)
        if not raw_in or len(raw_in) > 5_000_000:
            return 0
        inp = validator.load_json_strict(raw_in.decode("utf-8"))
        dl = time.monotonic() + budget_s
        res = try_solve(inp, deadline=dl)
        if res is None or not res.get("raw_json") or time.monotonic() >= dl:
            return 0
        raw_out_b = res["raw_json"].encode("utf-8")
        if len(raw_out_b) > MAX_GEO_JSON_BYTES:
            return 0
        # Ghi dòng đầu là JSON siêu dữ liệu, dòng thứ hai là `raw_json` nguyên bản (không double-encode)
        meta = json.dumps({
            "n": int(res["n_strict"]),
            "family": str(res.get("family") or ""),
            "proven": bool(res.get("proven_optimal")),
            "hit_cap": bool(res.get("hit_cap")),
        }, separators=(",", ":"), allow_nan=False).encode("utf-8")
        sys.stdout.buffer.write(meta + b"\n" + raw_out_b)
        sys.stdout.buffer.flush()
    except BaseException:
        pass
    return 0


def try_solve_bounded(inp, deadline):
    """Chạy `try_solve` với bảo đảm hạn cứng tuyệt đối (C1):
    - Đầu vào nhỏ an toàn (`is_fast_inprocess_safe`): chạy in-process trong `< 20 ms`.
    - Đầu vào lớn/nhiều đỉnh/tọa độ cực lớn: chạy qua tiến trình con `subprocess` độc lập (không nạp `scipy`),
      kill cứng & reap đúng `deadline`!
    Trả `dict(out, raw_json, n_strict, family, proven_optimal, hit_cap)` hoặc `None`."""
    now = time.monotonic()
    if deadline is not None and now >= deadline:
        return None
    if not isinstance(inp, dict) or not isinstance(inp.get("pieces"), list) or len(inp["pieces"]) != 1:
        return None
    p0 = inp["pieces"][0]
    if isinstance(p0, dict):
        if isinstance(p0.get("vertices"), list) and len(p0["vertices"]) > MAX_GEO_VERTICES:
            return None
        if isinstance(p0.get("id"), str) and len(p0["id"]) > MAX_GEO_JSON_BYTES:
            return None
    if is_fast_inprocess_safe(inp):
        return try_solve(inp, deadline=deadline)
    if deadline is None:
        return try_solve(inp, deadline=None)
    rem = deadline - now
    if rem < 0.45:
        return None
    try:
        payload_in = json.dumps(inp, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except Exception:
        return None
    if len(payload_in) > 5_000_000:
        return None

    proc = None
    tf_in = None
    try:
        # Dùng TemporaryFile cho stdin thay vì PIPE+communicate(input=...): trên Windows, `communicate(input)`
        # ghi đồng bộ vào stdin KHÔNG có timeout và sẽ bị treo chờ buffer pipe 4-64 KB khi payload lớn (> 4 KB)!
        tf_in = tempfile.TemporaryFile()
        tf_in.write(payload_in)
        tf_in.flush()
        tf_in.seek(0)
        rem_run = deadline - time.monotonic()
        if rem_run <= 0.05:
            return None
        proc = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--geo-worker", f"{max(0.05, rem_run - 0.05):.3f}"],
            stdin=tf_in,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        stdout_b, _ = proc.communicate(timeout=rem_run)
        if proc.returncode != 0 or not stdout_b or len(stdout_b) > MAX_GEO_JSON_BYTES + 4096 or b"\n" not in stdout_b:
            return None
        if time.monotonic() >= deadline:
            return None
        meta_b, raw_b = stdout_b.split(b"\n", 1)
        if not raw_b or len(raw_b) > MAX_GEO_JSON_BYTES or b"\n" in raw_b or b"\r" in raw_b:
            return None
        meta = validator.load_json_strict(meta_b.decode("utf-8"))
        if not isinstance(meta, dict):
            return None
        raw_n = meta.get("n", 0)
        if not validator._is_int(raw_n) or raw_n <= 0:
            return None
        n_s = int(raw_n)
        raw_json = raw_b.decode("utf-8")
        out = validator.load_json_strict(raw_json)
        if time.monotonic() >= deadline:
            return None
        if not (isinstance(out, dict) and isinstance(out.get("placements"), list) and out["placements"]):
            return None
        return {
            "out": out,
            "raw_json": raw_json,
            "n_strict": n_s,
            "family": str(meta.get("family") or ""),
            "proven_optimal": bool(meta.get("proven")),
            "hit_cap": bool(meta.get("hit_cap")),
        }
    except (subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError, MemoryError):
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=0.05)
            except Exception:
                pass
            try:
                if proc.poll() is not None and proc.stdout is not None:
                    proc.stdout.close()
            except (OSError, ValueError):
                pass
        return None
    finally:
        if tf_in is not None:
            try:
                tf_in.close()
            except OSError:
                pass


def try_solve(inp, spec=None, deadline=None):
    """Thử dựng nghiệm giải tích/hình học chính xác cho các lớp đầu vào có cấu trúc đơn giản.

    - Thoát ngay trong `< 0,05 ms` (`return None`) trên mọi bài toán đa mảnh (`len(pieces) != 1`, gồm toàn bộ 1.000 file train).
    - Trả `dict(out, n_strict, check, family, proven_optimal, hit_cap)` nếu tìm được lời giải hợp lệ strict, ngược lại `None`.
    """
    if not isinstance(inp, dict):
        return None
    pieces = inp.get("pieces")
    if not isinstance(pieces, list) or len(pieces) != 1:
        return None
    p = pieces[0]
    if isinstance(p, dict) and isinstance(p.get("vertices"), list) and len(p["vertices"]) > MAX_GEO_VERTICES:
        return None
    if deadline is not None and time.monotonic() >= deadline:
        return None
    try:
        spec = spec or validator.validate_input(inp)
    except Exception:
        return None
    if not spec["types"]:
        return None

    p = pieces[0]
    t = spec["types"].get(p.get("id"))
    if t is None:
        return None

    if t["circle"]:
        return _solve_homogeneous_circles(inp, spec, p, deadline)

    va = t["verts"]
    rect_info = _detect_exact_rectangle(va)
    if rect_info is not None:
        return _solve_homogeneous_rectangle(inp, spec, p, va, rect_info, deadline)

    return _solve_tight_fit_polygon(inp, spec, p, va, deadline)


if __name__ == "__main__" and len(sys.argv) >= 2 and sys.argv[1] == "--geo-worker":
    raise SystemExit(_run_worker_cli())
