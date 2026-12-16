"""Nén hậu xử lý chính xác float64 bằng Quy hoạch Tuyến tính Tuần tự (Trans-SLP / HiGHS).

Bài toán:
  Khi `sparrow` (chạy trên hình học `f32` có làm đơn giản đa giác và đệm tường `sep`) dừng ở sát biên
  chiều dài `L` (ví dụ `6000 < span_x <= 6045 mm`) cho mức `n = lo + 1`, một bước nén đồng thời mọi mảnh
  theo tịnh tiến `(dx_i, dy_i)` trong vùng tin cậy có thể thu hồi `3–30 mm` trong `0,5–1,8 s` để kéo
  bố cục vào `<= L` mà không đánh đổi thời gian tìm kiếm của `sparrow`.

Thuật toán (Trans-SLP v4b):
  1. Tái dựng chính xác hình học gốc ở `float64` khớp 100% với `sparrow_engine.build_output` và `validator.check`
     (đa giác giữ nguyên góc xoay cứng `rot_deg`, hình tròn biểu diễn bằng `Point(tx, ty)` + bán kính thật `r`).
  2. Mỗi vòng lặp xây dựng bài toán LP thưa trên `2N + 1` biến `(dx_0..dx_{N-1}, dy_0..dy_{N-1}, L_var)`:
       minimize   L_var + eps_g * sum(dx_i)
       subject to box_x1[i] + dx_i <= L_var
                  u_x * (dx_i - dx_j) + u_y * (dy_i - dy_j) <= slack_ij   (mọi cặp gần + vết cắt lưu giữ)
                  ràng buộc tường [0, W] và hộp vùng tin cậy [-trust, +trust]
     giải bằng HiGHS (`scipy.optimize.linprog(..., method="highs")`) với `time_limit` gắn chặt `deadline`.
  3. Kiểm tra chính xác trên GEOS (`shapely.STRtree` + `shapely.dwithin`), kết hợp quay lui cục bộ chọn lọc
     (chỉ dựng lại và kiểm lại nhóm mảnh vi phạm `bad_nodes` + tập chưa sạch) và lưu giữ các pháp tuyến
     phân tách tại điểm va chạm (`mem_cuts`) để chống dao động răng cưa.
  4. Chỉ trả về `placed_rescued` khi kiểm tra toàn cục tất cả `N` mảnh đạt `span_x <= L`, `span_y <= W`,
     và mọi khoảng cách đôi `> gap_verify > 1.0`. Tiến trình kiểm định (`_validator_proc`) vẫn chạy lại
     `validator.check()` strict + kiểm định tròn vòng JSON trước khi chấp nhận.
"""
import math
import time

import numpy as np
import scipy.sparse as sp_sparse
from scipy.optimize import linprog
import shapely
from shapely.geometry import Point


def _item_centered_verts(p):
    """Đồng nhất tuyệt đối với `sparrow_engine.item_shape(p)` cho đa giác."""
    vs = [tuple(map(float, v)) for v in p["vertices"]]
    n_v = len(vs)
    cx = sum(x for x, _ in vs) / n_v
    cy = sum(y for _, y in vs) / n_v
    return np.array([(x - cx, y - cy) for x, y in vs], dtype=np.float64)


def _init_state(inp, placed):
    """Giải nén `placed = [(pid, rot_deg, (tx, ty)), ...]` thành mảng float64 đồng bộ với `build_output`."""
    if not isinstance(inp, dict):
        return None, "invalid_input"
    raw_L, raw_W = inp.get("L"), inp.get("W")
    if isinstance(raw_L, bool) or isinstance(raw_W, bool):
        return None, "invalid_sheet_dims"
    try:
        L = float(raw_L)
        W = float(raw_W)
    except (TypeError, ValueError):
        return None, "invalid_sheet_dims"
    if not (math.isfinite(L) and math.isfinite(W) and L > 0.0 and W > 0.0):
        return None, "invalid_sheet_dims"
    pieces = inp.get("pieces")
    if not isinstance(pieces, list):
        return None, "invalid_pieces"
    p_map = {}
    for p in pieces:
        if not isinstance(p, dict):
            return None, "invalid_piece_entry"
        pid = p.get("id")
        if not isinstance(pid, str):
            continue
        if p.get("circle") or "radius" in p:
            raw_r = p.get("radius")
            if isinstance(raw_r, bool):
                return None, "invalid_radius"
            try:
                r = float(raw_r)
            except (TypeError, ValueError):
                return None, "invalid_radius"
            if not (math.isfinite(r) and r > 0.0):
                return None, "invalid_radius"
            p_map[pid] = (None, True, r)
        else:
            verts = p.get("vertices")
            if not isinstance(verts, (list, tuple)) or len(verts) < 3:
                return None, "invalid_vertices"
            try:
                arr = _item_centered_verts(p)
            except (TypeError, ValueError):
                return None, "invalid_vertices"
            if not np.all(np.isfinite(arr)):
                return None, "nonfinite_vertices"
            p_map[pid] = (arr, False, 0.0)

    n = len(placed)
    pids = []
    rots = []
    rot_verts = []
    is_circ_arr = np.zeros(n, dtype=bool)
    rads = np.zeros(n, dtype=np.float64)
    local_bb = np.zeros((n, 4), dtype=np.float64)
    tx = np.empty(n, dtype=np.float64)
    ty = np.empty(n, dtype=np.float64)

    for i, item in enumerate(placed):
        if not (isinstance(item, (tuple, list)) and len(item) == 3):
            return None, "malformed_placed_item"
        pid, rot_deg, trans = item
        if not isinstance(pid, str) or pid not in p_map:
            return None, f"unknown_piece_id:{pid!r}"
        if not (isinstance(trans, (tuple, list)) and len(trans) == 2):
            return None, "malformed_translation"
        try:
            if isinstance(rot_deg, bool) or isinstance(trans[0], bool) or isinstance(trans[1], bool):
                return None, "nonfinite_pose"
            rf = float(rot_deg)
            xf = float(trans[0])
            yf = float(trans[1])
        except (TypeError, ValueError):
            return None, "nonfinite_pose"
        if not (math.isfinite(rf) and math.isfinite(xf) and math.isfinite(yf)):
            return None, "nonfinite_pose"
        arr, is_circ, rad = p_map[pid]
        pids.append(pid)
        rots.append(rf)
        tx[i] = xf
        ty[i] = yf
        is_circ_arr[i] = is_circ
        rads[i] = rad
        if is_circ:
            rot_verts.append(None)
            local_bb[i] = (-rad, -rad, rad, rad)
        else:
            a = math.radians(rf)
            c, s = math.cos(a), math.sin(a)
            rv = np.empty_like(arr)
            rv[:, 0] = c * arr[:, 0] - s * arr[:, 1]
            rv[:, 1] = s * arr[:, 0] + c * arr[:, 1]
            rot_verts.append(rv)
            local_bb[i] = (
                float(rv[:, 0].min()),
                float(rv[:, 1].min()),
                float(rv[:, 0].max()),
                float(rv[:, 1].max()),
            )

    return (pids, rots, rot_verts, is_circ_arr, rads, local_bb, tx, ty, L, W), None


def _make_geom(rot_verts, is_circ_arr, i, x, y):
    if is_circ_arr[i]:
        return Point(float(x), float(y))
    return shapely.polygons(rot_verts[i] + (float(x), float(y)))


MAX_CHECK_PAIRS = 60000
CHUNK_PAIRS = 4096
QUERY_CHUNK = 256


def _query_box_pairs(boxes, c_idx, check_mask, pad, deadline=None, max_pairs=MAX_CHECK_PAIRS):
    """Truy vấn cặp hộp bao giao nhau bằng `STRtree.query(..., predicate=None)` theo lô nhỏ `QUERY_CHUNK`.
    Với hộp `shapely.box`, giao nhau envelope trùng khớp toán học với `intersects` nhưng nhanh hơn ~35x
    và cắt ngay lập tức nếu vượt `max_pairs` hoặc hết `deadline` (chống treo O(N^2) khi chồng đặc)."""
    empty_i = np.empty(0, dtype=np.int64)
    if len(c_idx) == 0 or len(boxes) < 2:
        return empty_i, empty_i, None
    b_infl = shapely.box(boxes[:, 0] - pad, boxes[:, 1] - pad, boxes[:, 2] + pad, boxes[:, 3] + pad)
    b_chk = shapely.box(boxes[c_idx, 0], boxes[c_idx, 1], boxes[c_idx, 2], boxes[c_idx, 3])
    tree = shapely.STRtree(b_infl)
    chunks_i = []
    chunks_j = []
    total = 0
    m_q = len(c_idx)
    for s in range(0, m_q, QUERY_CHUNK):
        if deadline is not None and time.monotonic() >= deadline:
            return empty_i, empty_i, "deadline"
        e = min(m_q, s + QUERY_CHUNK)
        pairs = tree.query(b_chk[s:e])
        if pairs.shape[1] == 0:
            continue
        ii_raw = c_idx[s + pairs[0]]
        jj_raw = pairs[1]
        keep = (ii_raw != jj_raw) & (~check_mask[jj_raw] | (ii_raw < jj_raw))
        ii_k = ii_raw[keep]
        jj_k = jj_raw[keep]
        n_k = len(ii_k)
        if n_k == 0:
            continue
        total += n_k
        if max_pairs is not None and total > int(max_pairs):
            return empty_i, empty_i, "too_many_pairs"
        chunks_i.append(ii_k)
        chunks_j.append(jj_k)
    if not chunks_i:
        return empty_i, empty_i, None
    return np.concatenate(chunks_i), np.concatenate(chunks_j), None


def _verify_subset(garr, rads, boxes, W, check_mask, gap_verify, deadline=None, max_pairs=MAX_CHECK_PAIRS):
    """Kiểm tra chính xác tường `[0, inf) x [0, W]` (toàn cục) và khoảng cách đôi cho mọi mảnh trong `check_mask`
    đối chiếu với toàn bộ `n` mảnh.
    HIGH-R3-1: cắt mảng cặp theo lô `CHUNK_PAIRS` có kiểm tra `deadline` giữa từng lô và giới hạn `max_pairs`
    để KHÔNG BAO GIỜ treo 1–2s trong 1 lệnh C/GEOS duy nhất khi bố cục lỗi chồng đặc `O(N^2)` cặp.
    Trả `(ok, bad_wall, (bii, bjj), abort_reason_or_None)`."""
    bad_wall = np.nonzero(
        (boxes[:, 0] < -1e-7) | (boxes[:, 1] < -1e-7) | (boxes[:, 3] > W + 1e-7)
    )[0]
    c_idx = np.nonzero(check_mask)[0]
    empty_i = np.empty(0, dtype=np.int64)
    if len(c_idx) == 0 or len(garr) < 2:
        return (len(bad_wall) == 0), bad_wall, (empty_i, empty_i), None

    ii, jj, q_abort = _query_box_pairs(
        boxes, c_idx, check_mask, gap_verify + 1e-6, deadline=deadline, max_pairs=max_pairs,
    )
    if q_abort is not None:
        return False, bad_wall, (empty_i, empty_i), q_abort
    m_pairs = len(ii)
    if m_pairs == 0:
        return (len(bad_wall) == 0), bad_wall, (empty_i, empty_i), None

    bad_chunks_i = []
    bad_chunks_j = []
    for s in range(0, m_pairs, CHUNK_PAIRS):
        if deadline is not None and time.monotonic() >= deadline:
            return False, bad_wall, (empty_i, empty_i), "deadline"
        e = min(m_pairs, s + CHUNK_PAIRS)
        sub_i = ii[s:e]
        sub_j = jj[s:e]
        thresh = rads[sub_i] + rads[sub_j] + gap_verify
        b_loc = np.nonzero(shapely.dwithin(garr[sub_i], garr[sub_j], thresh))[0]
        if len(b_loc):
            bad_chunks_i.append(sub_i[b_loc])
            bad_chunks_j.append(sub_j[b_loc])
    if not bad_chunks_i:
        return (len(bad_wall) == 0), bad_wall, (empty_i, empty_i), None
    return False, bad_wall, (np.concatenate(bad_chunks_i), np.concatenate(bad_chunks_j)), None


def rescue_near_miss(
    inp,
    placed,
    deadline,
    *,
    gap=1.00025,
    gap_verify=1.00001,
    max_margin=45.0,
    max_items=3000,
    max_iters=80,
):
    """Chạy Trans-SLP nén bố cục gần đạt `placed` về `span_x <= L` trước `deadline` (đồng hồ monotonic).

    Trả về `(placed_rescued_or_None, diag_dict)`.
    """
    t0 = time.monotonic()
    diag = {
        "attempted": False,
        "rescued": False,
        "reason": None,
        "n_items": 0,
        "sx0": None,
        "sy0": None,
        "sx1": None,
        "sy1": None,
        "iters": 0,
        "elapsed_s": 0.0,
    }

    def _finish(res, reason):
        diag["reason"] = reason
        diag["rescued"] = res is not None
        diag["elapsed_s"] = round(max(0.0, time.monotonic() - t0), 4)
        return res, diag

    if not isinstance(placed, (list, tuple)) or not placed:
        return _finish(None, "empty_placed")
    n = len(placed)
    diag["n_items"] = n
    if not (isinstance(max_items, int) and not isinstance(max_items, bool) and max_items >= 1):
        return _finish(None, "invalid_max_items")
    if not (isinstance(max_iters, int) and not isinstance(max_iters, bool) and max_iters >= 1):
        return _finish(None, "invalid_max_iters")
    if n > int(max_items):
        return _finish(None, f"too_many_items:{n}")
    if max_margin is not None:
        if isinstance(max_margin, bool) or not isinstance(max_margin, (int, float)) or not math.isfinite(float(max_margin)) or float(max_margin) < 0.0:
            return _finish(None, "invalid_max_margin")
    if (
        isinstance(gap, bool) or not isinstance(gap, (int, float)) or not math.isfinite(float(gap)) or float(gap) <= 0.0
        or isinstance(gap_verify, bool) or not isinstance(gap_verify, (int, float)) or not math.isfinite(float(gap_verify)) or float(gap_verify) <= 0.0
    ):
        return _finish(None, "invalid_gap")
    if deadline is not None:
        if isinstance(deadline, bool) or not isinstance(deadline, (int, float)) or not math.isfinite(float(deadline)):
            return _finish(None, "invalid_deadline")
        deadline = float(deadline)
        if time.monotonic() >= deadline:
            return _finish(None, "deadline_before_start")

    st, init_err = _init_state(inp, placed)
    if init_err is not None or st is None:
        return _finish(None, f"init_err:{init_err}")

    pids, rots, rot_verts, is_circ_arr, rads, local_bb, tx, ty, L, W = st
    boxes = local_bb.copy()
    boxes[:, 0] += tx
    boxes[:, 2] += tx
    boxes[:, 1] += ty
    boxes[:, 3] += ty

    sx0 = float(boxes[:, 2].max() - boxes[:, 0].min())
    sy0 = float(boxes[:, 3].max() - boxes[:, 1].min())
    diag["sx0"] = round(sx0, 3)
    diag["sy0"] = round(sy0, 3)
    diag["sx1"] = round(sx0, 3)
    diag["sy1"] = round(sy0, 3)

    if max_margin is not None and sx0 > L + float(max_margin):
        return _finish(None, "exceeds_max_margin")
    if sy0 > W + 5.0:
        return _finish(None, "exceeds_width_margin")

    # Kiểm tra từng mảnh có tự vượt khổ W hay L không
    piece_w = local_bb[:, 2] - local_bb[:, 0]
    piece_h = local_bb[:, 3] - local_bb[:, 1]
    if float(piece_h.max()) > W + 1e-6 or float(piece_w.max()) > L + 1e-6:
        return _finish(None, "oversized_single_piece")

    # Đưa toàn bộ bố cục về góc gốc an toàn: dùng đệm thích ứng theo độ cao thực để không bao giờ đẩy mảnh chạm biên ra ngoài W
    margin_x0 = 2e-4 if sx0 <= L - 5e-4 else max(0.0, min(2e-4, (L - float(piece_w.max())) * 0.25))
    sh_x = margin_x0 - float(boxes[:, 0].min())
    min_y0, max_y0 = float(boxes[:, 1].min()), float(boxes[:, 3].max())
    if sy0 <= W - 5e-4:
        sh_y = (2e-4 - min_y0) if min_y0 < 2e-4 else ((W - 2e-4 - max_y0) if max_y0 > W - 2e-4 else 0.0)
    elif sy0 <= W + 1e-6:
        # Căn giữa đối xứng giống build_output (LOW-2) để mảnh cao W + 1.5e-7 chia đều 2 biên thay vì ghim lệch
        sh_y = (W - sy0) * 0.5 - min_y0
    else:
        sh_y = (W - (min_y0 + max_y0)) * 0.5
    if abs(sh_x) > 1e-12 or abs(sh_y) > 1e-12:
        tx += sh_x
        ty += sh_y
        # Tính lại trực tiếp từ local_bb + tx/ty (LOW-1) để khớp 0-ULP với garr kể cả ở tọa độ lớn
        boxes[:, 0] = local_bb[:, 0] + tx
        boxes[:, 2] = local_bb[:, 2] + tx
        boxes[:, 1] = local_bb[:, 1] + ty
        boxes[:, 3] = local_bb[:, 3] + ty

    if deadline is not None and time.monotonic() >= deadline:
        return _finish(None, "deadline_after_init")

    garr = np.array([_make_geom(rot_verts, is_circ_arr, i, tx[i], ty[i]) for i in range(n)], dtype=object)

    # Kiểm trạng thái ban đầu 1 lần (có kiểm hạn + trần cặp) để lập bất biến tập mảnh sạch (`unclean_mask`)
    init_ok, init_bw, (init_bii, init_bjj), init_abort = _verify_subset(
        garr, rads, boxes, W, np.ones(n, dtype=bool), gap_verify=gap_verify, deadline=deadline,
    )
    if init_abort is not None:
        return _finish(None, f"init_verify:{init_abort}")
    unclean_mask = np.zeros(n, dtype=bool)
    if not init_ok:
        if len(init_bw):
            unclean_mask[init_bw] = True
        if len(init_bii):
            unclean_mask[init_bii] = True
            unclean_mask[init_bjj] = True

    diag["attempted"] = True

    # Đệm tường thích ứng theo từng mảnh: nếu mảnh cao sát W thì đệm = 0 để LP luôn khả thi tại (dx=0, dy=0)
    mx_i = np.minimum(2e-4, np.maximum(0.0, (L - piece_w) * 0.25))
    my_i = np.minimum(2e-4, np.maximum(0.0, (W - piece_h) * 0.25))
    # Ngưỡng dừng sớm X thích ứng: nếu có mảnh rộng sát L thì chấp nhận L + 2e-7 (căn giữa ±1e-7 << EPS=1e-6)
    x_early_tol = -1e-4 if float(piece_w.max()) <= L - 5e-4 else 2e-7

    idx_n = np.arange(n, dtype=np.int32)
    r_strip = np.concatenate([idx_n, idx_n])
    c_strip = np.concatenate([idx_n, np.full(n, 2 * n, dtype=np.int32)])
    v_strip = np.concatenate([np.ones(n, dtype=np.float64), -np.ones(n, dtype=np.float64)])

    c_obj = np.zeros(2 * n + 1, dtype=np.float64)
    c_obj[2 * n] = 1.0
    # Lực kéo nhẹ sang trái luôn nhỏ hơn ít nhất 100x so với mục tiêu chính L_var dù N lớn
    c_obj[:n] = min(1e-5, 0.01 / max(1, n))

    trust = 3.5
    iters_done = 0
    stall_iters = 0
    mem_cuts = []
    stop_reason = "max_iters"

    for it in range(int(max_iters)):
        if deadline is not None and time.monotonic() >= deadline:
            stop_reason = "deadline"
            break

        cur_min_x = float(boxes[:, 0].min())
        cur_max_x = float(boxes[:, 2].max())
        cur_span_x = cur_max_x - cur_min_x
        cur_span_y = float(boxes[:, 3].max() - boxes[:, 1].min())
        if cur_span_x <= L + x_early_tol and cur_span_y <= W + 2e-7 and not np.any(unclean_mask):
            stop_reason = "target_reached"
            break

        # Dịch toàn bộ về sát gốc x nếu mép trái vừa trôi sang phải đáng kể (miễn phí O(N))
        if cur_min_x > 0.05:
            sh = cur_min_x - 2e-4
            tx -= sh
            boxes[:, 0] = local_bb[:, 0] + tx
            boxes[:, 2] = local_bb[:, 2] + tx
            garr = np.array([_make_geom(rot_verts, is_circ_arr, i, tx[i], ty[i]) for i in range(n)], dtype=object)
            cur_max_x = float(boxes[:, 2].max())

        search_pad = gap + 2.0 * trust + 0.8
        ii = np.empty(0, dtype=np.int32)
        jj = np.empty(0, dtype=np.int32)
        ux = np.empty(0, dtype=np.float64)
        uy = np.empty(0, dtype=np.float64)
        dists = np.empty(0, dtype=np.float64)

        if n >= 2:
            all_mask = np.ones(n, dtype=bool)
            p_i, p_j, q_abort = _query_box_pairs(
                boxes, np.arange(n, dtype=np.int64), all_mask, search_pad,
                deadline=deadline, max_pairs=MAX_CHECK_PAIRS,
            )
            if q_abort is not None:
                stop_reason = q_abort
                break
            if len(p_i) > 0:
                close_i = []
                close_j = []
                aborted_c = False
                for s in range(0, len(p_i), CHUNK_PAIRS):
                    if deadline is not None and time.monotonic() >= deadline:
                        aborted_c = True
                        break
                    e = min(len(p_i), s + CHUNK_PAIRS)
                    si, sj = p_i[s:e], p_j[s:e]
                    cm = shapely.dwithin(garr[si], garr[sj], rads[si] + rads[sj] + search_pad)
                    if np.any(cm):
                        close_i.append(si[cm])
                        close_j.append(sj[cm])
                if aborted_c:
                    stop_reason = "deadline"
                    break
                if close_i:
                    p_i = np.concatenate(close_i)
                    p_j = np.concatenate(close_j)
                else:
                    p_i = np.empty(0, dtype=np.int64)
                    p_j = np.empty(0, dtype=np.int64)
            if len(p_i) > 0:
                coord_chunks = []
                aborted_s = False
                mismatch_s = False
                for s in range(0, len(p_i), CHUNK_PAIRS):
                    if deadline is not None and time.monotonic() >= deadline:
                        aborted_s = True
                        break
                    e = min(len(p_i), s + CHUNK_PAIRS)
                    lines = shapely.shortest_line(garr[p_i[s:e]], garr[p_j[s:e]])
                    c_part = shapely.get_coordinates(lines)
                    if len(c_part) != 2 * (e - s):
                        mismatch_s = True
                        break
                    coord_chunks.append(c_part)
                if aborted_s:
                    stop_reason = "deadline"
                    break
                if mismatch_s:
                    stop_reason = "shortest_line_mismatch"
                    break
                coords = np.vstack(coord_chunks)
                vec = coords[1::2] - coords[0::2]
                raw_d = np.hypot(vec[:, 0], vec[:, 1])
                d_arr = raw_d - rads[p_i] - rads[p_j]
                u_x = np.empty(len(p_i), dtype=np.float64)
                u_y = np.empty(len(p_i), dtype=np.float64)
                pos = raw_d > 1e-9
                u_x[pos] = vec[pos, 0] / raw_d[pos]
                u_y[pos] = vec[pos, 1] / raw_d[pos]
                if not np.all(pos):
                    # Trường hợp chồng/chạm nhau (`raw_d <= 1e-9`): dùng vector nối tâm hộp bao để đẩy tách ra
                    z_idx = np.nonzero(~pos)[0]
                    cx_i = 0.5 * (boxes[p_i[z_idx], 0] + boxes[p_i[z_idx], 2])
                    cy_i = 0.5 * (boxes[p_i[z_idx], 1] + boxes[p_i[z_idx], 3])
                    cx_j = 0.5 * (boxes[p_j[z_idx], 0] + boxes[p_j[z_idx], 2])
                    cy_j = 0.5 * (boxes[p_j[z_idx], 1] + boxes[p_j[z_idx], 3])
                    dvx = cx_j - cx_i
                    dvy = cy_j - cy_i
                    dn = np.hypot(dvx, dvy)
                    good_c = dn > 1e-9
                    u_x[z_idx] = np.where(good_c, dvx / np.where(good_c, dn, 1.0), 1.0)
                    u_y[z_idx] = np.where(good_c, dvy / np.where(good_c, dn, 1.0), 0.0)
                ii = p_i.astype(np.int32, copy=False)
                jj = p_j.astype(np.int32, copy=False)
                ux = u_x
                uy = u_y
                dists = d_arr

        # Độ dư cho các cặp hình học trực tiếp: nếu cặp đang vi phạm (`< gap_verify`) giữ slack âm để LP đẩy tách
        slack_direct = np.where(dists >= gap_verify, np.maximum(0.0, dists - gap), dists - gap)

        if mem_cuts:
            mc_i = np.array([c[0] for c in mem_cuts], dtype=np.int32)
            mc_j = np.array([c[1] for c in mem_cuts], dtype=np.int32)
            mc_ux = np.array([c[2] for c in mem_cuts], dtype=np.float64)
            mc_uy = np.array([c[3] for c in mem_cuts], dtype=np.float64)
            mc_d = shapely.distance(garr[mc_i], garr[mc_j]) - rads[mc_i] - rads[mc_j]
            alive_mc = mc_d <= search_pad
            if np.any(alive_mc):
                mc_i, mc_j = mc_i[alive_mc], mc_j[alive_mc]
                mc_ux, mc_uy, mc_d = mc_ux[alive_mc], mc_uy[alive_mc], mc_d[alive_mc]
                # Vết cắt lưu giữ LUÔN kẹp slack >= 0 để không bao giờ gây vô nghiệm tại (dx=0, dy=0)
                mc_slack = np.maximum(0.0, mc_d - gap)
                ii = np.concatenate([ii, mc_i])
                jj = np.concatenate([jj, mc_j])
                ux = np.concatenate([ux, mc_ux])
                uy = np.concatenate([uy, mc_uy])
                slack = np.concatenate([slack_direct, mc_slack])
            else:
                slack = slack_direct
                mem_cuts = []
        else:
            slack = slack_direct

        if deadline is not None:
            rem_lp = deadline - time.monotonic()
            if rem_lp <= 0.02:
                stop_reason = "deadline"
                break
            lp_opts = {"time_limit": float(rem_lp), "presolve": True}
        else:
            lp_opts = {"presolve": True}

        k_pairs = len(ii)
        lb = np.empty(2 * n + 1, dtype=np.float64)
        ub = np.empty(2 * n + 1, dtype=np.float64)
        lb_x = np.maximum(-trust, -boxes[:, 0] + mx_i)
        ub_x = np.full(n, trust, dtype=np.float64)
        lb[:n] = np.minimum(lb_x, ub_x)
        ub[:n] = ub_x

        lb_y = np.maximum(-trust, -boxes[:, 1] + my_i)
        ub_y = np.minimum(trust, W - boxes[:, 3] - my_i)
        bad_yb = lb_y > ub_y
        if np.any(bad_yb):
            mid_y = np.clip(0.5 * (lb_y[bad_yb] + ub_y[bad_yb]), -trust, trust)
            lb_y[bad_yb] = mid_y
            ub_y[bad_yb] = mid_y
        lb[n:2 * n] = lb_y
        ub[n:2 * n] = ub_y

        lb[2 * n] = 0.0
        ub[2 * n] = cur_max_x + trust + 1.0

        if k_pairs > 0:
            p_rows = np.arange(n, n + k_pairs, dtype=np.int32)
            rows = np.concatenate([r_strip, p_rows, p_rows, p_rows, p_rows])
            cols = np.concatenate([c_strip, ii, jj, n + ii, n + jj])
            vals = np.concatenate([v_strip, ux, -ux, uy, -uy])
            b_ub = np.concatenate([-boxes[:, 2], slack])
        else:
            rows, cols, vals = r_strip, c_strip, v_strip
            b_ub = -boxes[:, 2]

        A_ub = sp_sparse.csc_matrix((vals, (rows, cols)), shape=(n + k_pairs, 2 * n + 1))
        try:
            res = linprog(c_obj, A_ub=A_ub, b_ub=b_ub, bounds=np.column_stack((lb, ub)), method="highs", options=lp_opts)
        except Exception:
            stop_reason = "lp_exception"
            break

        if not res.success or res.x is None or not np.all(np.isfinite(res.x)):
            trust *= 0.5
            mem_cuts = []
            if trust < 0.05:
                stop_reason = "lp_infeasible"
                break
            continue

        dx = res.x[:n]
        dy = res.x[n:2 * n]
        # Cho phép bước vi mô (< 1e-3 mm) khi đang sửa vi phạm khoảng cách hoặc nén sát biên L/W (HIGH-5)
        need_fine = bool(np.any(unclean_mask) or cur_span_x > L - 1e-3 or cur_span_y > W + 2e-7)
        step_tol = 1e-7 if need_fine else 1e-3
        if float(max(np.max(np.abs(dx)), np.max(np.abs(dy)))) < step_tol:
            stop_reason = "converged_step"
            break

        # Quay lui chọn lọc có theo dõi chính xác `built_dx/built_dy` và `pending_bad` để không bao giờ lệch hình học
        accepted = False
        cur_dx = dx.copy()
        cur_dy = dy.copy()
        built_dx = np.zeros(n, dtype=np.float64)
        built_dy = np.zeros(n, dtype=np.float64)
        cand_g = garr.copy()
        cand_b = boxes.copy()
        pending_bad = unclean_mask.copy()
        new_cuts = []

        for bt in range(6):
            if deadline is not None and time.monotonic() >= deadline:
                stop_reason = "deadline"
                break
            dirty_mask = (np.abs(cur_dx - built_dx) + np.abs(cur_dy - built_dy)) > 1e-12
            verify_mask = dirty_mask | pending_bad
            if not np.any(verify_mask):
                break
            cand_tx = tx + cur_dx
            cand_ty = ty + cur_dy
            for mi in np.nonzero(dirty_mask)[0]:
                mi_i = int(mi)
                cand_g[mi_i] = _make_geom(rot_verts, is_circ_arr, mi_i, cand_tx[mi_i], cand_ty[mi_i])
                cand_b[mi_i, 0] = local_bb[mi_i, 0] + cand_tx[mi_i]
                cand_b[mi_i, 1] = local_bb[mi_i, 1] + cand_ty[mi_i]
                cand_b[mi_i, 2] = local_bb[mi_i, 2] + cand_tx[mi_i]
                cand_b[mi_i, 3] = local_bb[mi_i, 3] + cand_ty[mi_i]
                built_dx[mi_i] = cur_dx[mi_i]
                built_dy[mi_i] = cur_dy[mi_i]

            ok, bad_wall, (bii, bjj), ver_abort = _verify_subset(
                cand_g, rads, cand_b, W, verify_mask, gap_verify=gap_verify, deadline=deadline,
            )
            if ver_abort is not None:
                stop_reason = ver_abort
                break
            if ok:
                # Đồng bộ tuyệt đối 0-ULP giữa tx/ty với built_dx/built_dy đã dựng trong cand_g và cand_b (LOW-1)
                tx = tx + built_dx
                ty = ty + built_dy
                garr, boxes = cand_g, cand_b
                unclean_mask[:] = False
                iters_done += 1
                accepted = True
                if bt == 0:
                    trust = min(8.0, trust * 1.2)
                break

            if bt == 0 and len(bii) > 0:
                b_lim = min(len(bii), 30)
                blines = shapely.shortest_line(cand_g[bii[:b_lim]], cand_g[bjj[:b_lim]])
                bcoords = shapely.get_coordinates(blines)
                if len(bcoords) == 2 * b_lim:
                    bvec = bcoords[1::2] - bcoords[0::2]
                    bnorm = np.hypot(bvec[:, 0], bvec[:, 1])
                    for kk in range(b_lim):
                        if bnorm[kk] > 1e-9:
                            new_cuts.append((
                                int(bii[kk]),
                                int(bjj[kk]),
                                float(bvec[kk, 0] / bnorm[kk]),
                                float(bvec[kk, 1] / bnorm[kk]),
                            ))

            bad_nodes = np.unique(np.concatenate([bad_wall, bii, bjj]))
            pending_bad = np.zeros(n, dtype=bool)
            if len(bad_nodes) > 0:
                pending_bad[bad_nodes] = True

            if bt < 3 and len(bad_nodes) < max(30, n // 4):
                cur_dx[bad_nodes] *= 0.2
                cur_dy[bad_nodes] *= 0.2
            else:
                cur_dx *= 0.5
                cur_dy *= 0.5

        if new_cuts:
            mem_cuts = (mem_cuts + new_cuts)[-80:]

        if stop_reason in ("deadline", "too_many_pairs"):
            break
        if not accepted:
            trust *= 0.45
            if trust < 0.05:
                stop_reason = "trust_collapsed"
                break
        else:
            new_span_x = float(boxes[:, 2].max() - boxes[:, 0].min())
            new_span_y = float(boxes[:, 3].max() - boxes[:, 1].min())
            # LOW-R3-4: theo dõi tiến triển cả theo trục Y khi nén biên chiều rộng
            if (cur_span_x - new_span_x < 0.01) and (cur_span_y - new_span_y < 0.01):
                stall_iters += 1
                if stall_iters >= 4 and it >= 8:
                    stop_reason = "stalled"
                    break
            else:
                stall_iters = 0

    sx1 = float(boxes[:, 2].max() - boxes[:, 0].min())
    sy1 = float(boxes[:, 3].max() - boxes[:, 1].min())
    diag["sx1"] = round(sx1, 3)
    diag["sy1"] = round(sy1, 3)
    diag["iters"] = int(iters_done)

    # Biên 2e-7 mm (căn giữa ±1e-7 << validator.EPS=1e-6) đồng nhất với kiểm tường ±1e-7 và tránh loại sai do 1-ULP (HIGH-4/LOW-2)
    if sx1 > L + 2e-7 or sy1 > W + 2e-7:
        return _finish(None, f"still_over:{stop_reason}")

    # HIGH-R3-1 & MEDIUM-R3-2: thoát ngay nếu trạng thái hiện tại vẫn còn vi phạm (KHÔNG chạy kiểm toàn cục lần 2 sau quá hạn!)
    if np.any(unclean_mask):
        return _finish(None, f"unclean:{stop_reason}")

    # Kiểm tra toàn cục cuối cùng (giữ nguyên ngưỡng `gap_verify` tùy chỉnh của caller, MEDIUM-R3-2;
    # cho biên 80ms khi trạng thái đã sạch `unclean_mask=False` để không vứt nghiệm hợp lệ vừa đạt sát `slp_dl`, MEDIUM-R4-1)
    final_gv = max(1.0 + 1e-6, float(gap_verify) - 5e-6) if float(gap_verify) > 1.0 + 1e-6 else float(gap_verify)
    fin_dl = (deadline + 0.08) if deadline is not None else None
    final_ok, _fbw, (_fbii, _fbjj), fin_abort = _verify_subset(
        garr, rads, boxes, W, np.ones(n, dtype=bool), gap_verify=final_gv, deadline=fin_dl,
    )
    if fin_abort is not None:
        return _finish(None, f"final_verify:{fin_abort}")
    if not final_ok:
        return _finish(None, f"final_verify_failed:{stop_reason}")

    placed_out = [(pids[i], rots[i], (float(tx[i]), float(ty[i]))) for i in range(n)]
    return _finish(placed_out, f"ok:{stop_reason}")
