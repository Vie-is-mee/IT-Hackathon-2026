"""Validator độc lập (oracle của đội) cho đề IT Hackathon 2026 — vòng loại.

Khác checker.py bản B0:
  * Broad-phase dùng AABB thật của hình (hình tròn = [cx-r, cy-r, cx+r, cy+r]) nới GAP mọi hướng,
    truy vấn đối xứng nên kết quả không phụ thuộc thứ tự placements (sửa lỗi bỏ sót hình tròn).
  * Narrow-phase chính xác: polygon-polygon = shapely.distance (0 nếu giao/chứa nhau),
    tròn-polygon = distance(tâm, polygon) - r (0 nếu tâm nằm trong), tròn-tròn = |c1-c2| - r1 - r2.
  * Kiểm schema đầu vào/đầu ra chặt: NaN/Infinity, bool làm số, thiếu trường, sai kích thước mảng.
  * Trả cả điểm "raw" (bỏ các bộ vi phạm, như mô tả checker trong đề) và "strict"
    (bất kỳ lỗi nào => n = 0, WA = L*W, như đoạn "Công bố và chấm điểm" của đề). Dùng strict để ra quyết định.

Đây KHÔNG phải checker chính thức của BTC; nó mô phỏng đúng các quy tắc đã viết trong đề.
"""
import json
import math
import time
from collections import defaultdict

import numpy as np
import shapely
from shapely.geometry import Point, Polygon, box

GAP = 1.0
EPS = 1e-6


class InputError(ValueError):
    pass


def _reject_constant(c):
    raise ValueError(f"giá trị không hữu hạn trong JSON: {c}")


def load_json_strict(text):
    """json.loads nhưng từ chối NaN / Infinity / -Infinity (json mặc định của Python chấp nhận)."""
    return json.loads(text, parse_constant=_reject_constant)


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def signed_area(v):
    v = np.asarray(v, float)
    x, y = v[:, 0], v[:, 1]
    return (np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2


def validate_input(inp):
    """Kiểm đầu vào theo cam kết của đề. Trả spec chuẩn hóa; ném InputError nếu sai. Không sửa đỉnh gốc."""
    if not isinstance(inp, dict):
        raise InputError("đầu vào không phải object")
    L, W = inp.get("L"), inp.get("W")
    if not (_is_num(L) and _is_num(W) and L > 0 and W > 0):
        raise InputError("L/W không hợp lệ")
    pieces = inp.get("pieces")
    if not isinstance(pieces, list):
        raise InputError("thiếu pieces")
    types, warnings = {}, []
    for k, p in enumerate(pieces):
        if not isinstance(p, dict):
            raise InputError(f"pieces[{k}] không phải object")
        pid = p.get("id")
        if not isinstance(pid, str) or pid in types:
            raise InputError(f"pieces[{k}]: id thiếu/trùng: {pid!r}")
        q = p.get("quantity")
        if not (_is_int(q) and q >= 1):
            raise InputError(f"{pid}: quantity không hợp lệ: {q!r}")
        has_v, has_r = "vertices" in p, "radius" in p
        if has_v == has_r:
            raise InputError(f"{pid}: phải có đúng một trong vertices/radius")
        if has_r:
            r = p["radius"]
            if not (_is_num(r) and r >= 1):
                raise InputError(f"{pid}: radius không hợp lệ: {r!r}")
            if not _is_int(r):
                warnings.append(f"{pid}: radius không nguyên ({r})")
            types[pid] = dict(id=pid, qty=q, circle=True, radius=float(r), verts=None,
                              area=math.pi * float(r) ** 2)
        else:
            v = p["vertices"]
            if not (isinstance(v, list) and len(v) >= 3 and all(
                    isinstance(a, list) and len(a) == 2 and _is_num(a[0]) and _is_num(a[1]) for a in v)):
                raise InputError(f"{pid}: vertices sai định dạng")
            if len(v) > 256:
                warnings.append(f"{pid}: {len(v)} đỉnh > 256")
            va = np.asarray(v, float)
            sa = signed_area(va)
            if not sa > 0:
                raise InputError(f"{pid}: diện tích có dấu <= 0 (không CCW hoặc suy biến)")
            if not Polygon(va).is_valid:
                raise InputError(f"{pid}: đa giác không đơn")
            types[pid] = dict(id=pid, qty=q, circle=False, radius=0.0, verts=va, area=float(sa))
    if len(types) > 30:
        warnings.append(f"{len(types)} loại mảnh > 30")
    if sum(t["qty"] for t in types.values()) > 40:
        warnings.append("tổng số mảnh một bộ > 40")
    set_area = sum(t["qty"] * t["area"] for t in types.values())
    return dict(L=float(L), W=float(W), types=types, set_area=set_area, warnings=warnings)


def upper_bound(spec):
    """Cận trên diện tích floor(LW/A_set); nhân (1+1e-12) để không bao giờ đánh giá thấp do làm tròn."""
    if spec["set_area"] <= 0:
        return 0
    return int(math.floor(spec["L"] * spec["W"] / spec["set_area"] * (1 + 1e-12)))


def fit_rigid(src, dst):
    """Phép xoay + dời khớp nhất src -> dst (trung bình đỉnh + số phức, như đề mô tả).
    Trả (đa giác khớp, độ lệch lớn nhất). Phép lật/scale không khớp được => độ lệch lớn."""
    a = np.asarray(src, float)
    b = np.asarray(dst, float)
    za = a[:, 0] + 1j * a[:, 1]
    zb = b[:, 0] + 1j * b[:, 1]
    ca, cb = za.mean(), zb.mean()
    s = np.sum(np.conj(za - ca) * (zb - cb))
    rot = s / abs(s) if abs(s) > 0 else 1.0
    fitted = cb + rot * (za - ca)
    dev = float(np.max(np.abs(fitted - zb)))
    return np.stack([fitted.real, fitted.imag], axis=1), dev


def check(inp, out, spec=None):
    """Kiểm một lời giải. inp: dict đầu vào (hoặc spec qua tham số). out: object đã parse.

    Trả dict: valid, n_raw (bộ không vi phạm), n_strict, WA_raw, WA_strict, set_area, errors,
    bad_sets, upper_bound; thêm khóa tương thích checker cũ: n (= n_raw), WA (= WA_raw), utilization.
    """
    spec = spec or validate_input(inp)
    L, W, types, A = spec["L"], spec["W"], spec["types"], spec["set_area"]
    errors, bad_sets = [], set()
    fatal = False

    def result():
        good = [s for s in by_set if s not in bad_sets] if not fatal else []
        n_raw = len(good)
        valid = not errors
        n_strict = n_raw if valid else 0
        return dict(valid=valid, n_raw=n_raw, n_strict=n_strict, WA_raw=L * W - n_raw * A,
                    WA_strict=L * W - n_strict * A, set_area=A, errors=errors, bad_sets=sorted(map(str, bad_sets)),
                    upper_bound=upper_bound(spec), n=n_raw, WA=L * W - n_raw * A, utilization=n_raw * A / (L * W))

    by_set = defaultdict(lambda: defaultdict(int))
    if not isinstance(out, dict) or not isinstance(out.get("placements"), list):
        errors.append("đầu ra phải là object có mảng placements")
        fatal = True
        return result()

    geoms, rads, sids, idxs, kinds = [], [], [], [], []
    for idx, pl in enumerate(out["placements"]):
        if not isinstance(pl, dict):
            errors.append(f"#{idx}: placement không phải object")
            continue
        sid, pid = pl.get("set_id"), pl.get("piece_id")
        if not _is_int(sid) or sid < 0:
            errors.append(f"#{idx}: set_id phải là số nguyên không âm (nhận {sid!r})")
            bad_sets.add(repr(sid))
            sid = repr(sid)
        t = types.get(pid) if isinstance(pid, str) else None
        if t is None:
            errors.append(f"#{idx}: piece_id không tồn tại: {pid!r}")
            bad_sets.add(sid)
            continue
        by_set[sid][pid] += 1
        if t["circle"]:
            c = pl.get("center")
            if not (isinstance(c, list) and len(c) == 2 and _is_num(c[0]) and _is_num(c[1])):
                errors.append(f"#{idx} ({pid}): center thiếu/sai định dạng")
                bad_sets.add(sid)
                continue
            cx, cy = float(c[0]), float(c[1])
            r = t["radius"]
            if cx - r < -EPS or cy - r < -EPS or cx + r > L + EPS or cy + r > W + EPS:
                errors.append(f"#{idx} (set {sid}, {pid}): ra ngoài tấm vải")
                bad_sets.add(sid)
            geoms.append(Point(cx, cy))
            rads.append(r)
            kinds.append("c")
        else:
            v = pl.get("vertices")
            if not (isinstance(v, list) and len(v) == len(t["verts"]) and all(
                    isinstance(a, list) and len(a) == 2 and _is_num(a[0]) and _is_num(a[1]) for a in v)):
                errors.append(f"#{idx} (set {sid}, {pid}): vertices thiếu/sai số đỉnh/sai định dạng")
                bad_sets.add(sid)
                continue
            fitted, dev = fit_rigid(t["verts"], v)
            if not dev <= EPS:
                errors.append(f"#{idx} (set {sid}, {pid}): không phải bản xoay+dời (lệch {dev:.3g} mm)")
                bad_sets.add(sid)
                continue
            if (fitted[:, 0].min() < -EPS or fitted[:, 1].min() < -EPS
                    or fitted[:, 0].max() > L + EPS or fitted[:, 1].max() > W + EPS):
                errors.append(f"#{idx} (set {sid}, {pid}): ra ngoài tấm vải")
                bad_sets.add(sid)
            geoms.append(Polygon(fitted))
            rads.append(0.0)
            kinds.append("p")
        sids.append(sid)
        idxs.append(idx)

    for sid, cnt in by_set.items():
        for pid, t in types.items():
            if cnt.get(pid, 0) != t["qty"]:
                errors.append(f"set {sid}: {pid} có {cnt.get(pid, 0)}/{t['qty']} mảnh")
                bad_sets.add(sid)
                break

    for i, j, d in gap_violations(geoms, rads):
        errors.append(f"#{idxs[i]} (set {sids[i]}) và #{idxs[j]} (set {sids[j]}): cách {max(d, 0.0):.9f} mm < {GAP} mm")
        bad_sets.add(sids[i])
        bad_sets.add(sids[j])
    return result()


def gap_violations(geoms, rads, gap=GAP, eps=EPS):
    """Mọi cặp (i<j, d) có khoảng cách < gap - eps. Broad-phase AABB thật nới gap, đối xứng, bất biến thứ tự."""
    m = len(geoms)
    if m < 2:
        return []
    g = np.array(geoms, dtype=object)
    r = np.asarray(rads, float)
    bb = shapely.bounds(g)
    bb[:, 0] -= r
    bb[:, 1] -= r
    bb[:, 2] += r
    bb[:, 3] += r
    boxes = shapely.box(bb[:, 0], bb[:, 1], bb[:, 2], bb[:, 3])
    tree = shapely.STRtree(boxes)
    q = shapely.box(bb[:, 0] - gap, bb[:, 1] - gap, bb[:, 2] + gap, bb[:, 3] + gap)
    ii, jj = tree.query(q, predicate="intersects")
    keep = ii < jj
    ii, jj = ii[keep], jj[keep]
    if len(ii) == 0:
        return []
    d = shapely.distance(g[ii], g[jj]) - r[ii] - r[jj]
    bad = d < gap - eps
    return [(int(a), int(b), float(c)) for a, b, c in zip(ii[bad], jj[bad], d[bad])]


def gap_violations_bruteforce(geoms, rads, gap=GAP, eps=EPS):
    """Oracle O(M^2) cho test vi sai."""
    out = []
    for i in range(len(geoms)):
        for j in range(i + 1, len(geoms)):
            d = geoms[i].distance(geoms[j]) - rads[i] - rads[j]
            if d < gap - eps:
                out.append((i, j, d))
    return out


def score_output(inp, out_path, timed_out=False):
    """Chấm một file đầu ra đã serialize (đọc lại từ đĩa, JSON chặt). Thiếu file/parse lỗi/timeout => strict WA = L*W."""
    t0 = time.perf_counter()
    spec = validate_input(inp)
    L, W = spec["L"], spec["W"]
    base = dict(valid=False, n_raw=0, n_strict=0, WA_raw=L * W, WA_strict=L * W, set_area=spec["set_area"],
                upper_bound=upper_bound(spec), errors=[])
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
        base = dict(base, valid=False, n_strict=0, WA_strict=L * W, errors=["quá giờ"] + base["errors"])
    base["validate_s"] = time.perf_counter() - t0
    return base


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    with open(sys.argv[1], encoding="utf-8") as f:
        inp = load_json_strict(f.read())
    res = score_output(inp, sys.argv[2])
    print(json.dumps({k: v for k, v in res.items() if k not in ("errors", "bad_sets")}, ensure_ascii=False))
    for e in res["errors"][:30]:
        print(" -", e)
    sys.exit(0 if res["valid"] else 1)
