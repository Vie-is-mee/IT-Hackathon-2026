"""Checker hình học vector, mô phỏng quy tắc chấm của đề thi IT Hackathon 2026.

Từ P0 (14/12/2026): `check` chuyển sang validator.py (broad-phase AABB thật có bán kính, schema chặt,
điểm strict). Hàm cũ giữ nguyên dưới tên `check_b0` CHỈ để test hồi quy ghi nhận lỗi bỏ sót hình tròn;
không dùng check_b0 làm oracle.

Dùng:  python checker.py input.json output.json
"""
import json
import math
import sys
from collections import defaultdict

import numpy as np
from shapely import STRtree
from shapely.geometry import Point, Polygon

GAP = 1.0
EPS = 1e-6


def polygon_area(v):
    v = np.asarray(v, dtype=float)
    x, y = v[:, 0], v[:, 1]
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2


def piece_area(p):
    if "radius" in p:
        return math.pi * p["radius"] ** 2
    return polygon_area(p["vertices"])


def fit_rigid(src, dst):
    """Tìm phép xoay + dời khớp nhất src -> dst (số phức). Trả về đa giác khớp và sai lệch lớn nhất."""
    a = np.asarray(src, float)
    b = np.asarray(dst, float)
    za = a[:, 0] + 1j * a[:, 1]
    zb = b[:, 0] + 1j * b[:, 1]
    ca, cb = za.mean(), zb.mean()
    s = np.sum(np.conj(za - ca) * (zb - cb))
    rot = s / abs(s) if abs(s) > 0 else 1.0
    fitted = cb + rot * (za - ca)
    dev = np.max(np.abs(fitted - zb))
    return np.stack([fitted.real, fitted.imag], axis=1), dev


def check_b0(inp, out):
    """B0 (lỗi): bỏ sót va chạm có hình tròn, phụ thuộc thứ tự placements. Xem tests/test_validator.py."""
    L, W = inp["L"], inp["W"]
    types = {p["id"]: p for p in inp["pieces"]}
    set_area = sum(p["quantity"] * piece_area(p) for p in inp["pieces"])
    errors = []
    bad_sets = set()

    shapes = []  # (set_id, geom, kind, extra)
    by_set = defaultdict(lambda: defaultdict(int))
    for idx, pl in enumerate(out.get("placements", [])):
        sid = pl.get("set_id")
        pid = pl.get("piece_id")
        t = types.get(pid)
        if t is None:
            errors.append(f"#{idx}: piece_id không tồn tại: {pid}")
            bad_sets.add(sid)
            continue
        by_set[sid][pid] += 1
        if "radius" in t:
            if "center" not in pl:
                errors.append(f"#{idx}: hình tròn thiếu center")
                bad_sets.add(sid)
                continue
            cx, cy = pl["center"]
            r = t["radius"]
            if cx - r < -EPS or cy - r < -EPS or cx + r > L + EPS or cy + r > W + EPS:
                errors.append(f"#{idx} (set {sid}, {pid}): ra ngoài tấm vải")
                bad_sets.add(sid)
            shapes.append((sid, Point(cx, cy), "c", r, idx))
        else:
            v = pl.get("vertices")
            if v is None or len(v) != len(t["vertices"]):
                errors.append(f"#{idx} (set {sid}, {pid}): sai số đỉnh")
                bad_sets.add(sid)
                continue
            fitted, dev = fit_rigid(t["vertices"], v)
            if dev > EPS:
                errors.append(f"#{idx} (set {sid}, {pid}): biến dạng/lật, lệch {dev:.3g} mm")
                bad_sets.add(sid)
                continue
            if (fitted[:, 0].min() < -EPS or fitted[:, 1].min() < -EPS
                    or fitted[:, 0].max() > L + EPS or fitted[:, 1].max() > W + EPS):
                errors.append(f"#{idx} (set {sid}, {pid}): ra ngoài tấm vải")
                bad_sets.add(sid)
            shapes.append((sid, Polygon(fitted), "p", 0.0, idx))

    # Đủ bộ
    for sid, cnt in by_set.items():
        for pid, t in types.items():
            if cnt.get(pid, 0) != t["quantity"]:
                errors.append(f"set {sid}: {pid} có {cnt.get(pid, 0)}/{t['quantity']} mảnh")
                bad_sets.add(sid)
                break

    # Khe cắt
    geoms = [s[1] for s in shapes]
    if geoms:
        tree = STRtree(geoms)
        pad = [s[3] + GAP for s in shapes]
        for i, (sid, g, kind, r, idx) in enumerate(shapes):
            cand = tree.query(g.buffer(pad[i], quad_segs=4) if kind == "p" else g.buffer(r + GAP + 1))
            for j in cand:
                if j <= i:
                    continue
                sj, gj, kj, rj, idxj = shapes[j]
                d = g.distance(gj) - r - rj
                if kind == "c" and kj == "c":
                    d = g.distance(gj) - r - rj
                if d < GAP - EPS:
                    errors.append(f"#{idx} (set {sid}) và #{idxj} (set {sj}): cách {max(d, 0):.6f} mm < 1 mm")
                    bad_sets.add(sid)
                    bad_sets.add(sj)

    good = [s for s in by_set if s not in bad_sets]
    n = len(good)
    wa = L * W - n * set_area
    return {
        "valid": len(errors) == 0,
        "n": n,
        "WA": wa,
        "utilization": n * set_area / (L * W),
        "set_area": set_area,
        "errors": errors,
    }


def check(inp, out):
    """Kiểm lời giải bằng validator độc lập. Giữ các khóa cũ (valid, n, WA, utilization, set_area, errors)."""
    from validator import check as vcheck
    return vcheck(inp, out)


if __name__ == "__main__":
    from validator import load_json_strict
    sys.stdout.reconfigure(encoding="utf-8")
    inp = load_json_strict(open(sys.argv[1], encoding="utf-8").read())
    out = load_json_strict(open(sys.argv[2], encoding="utf-8").read())
    res = check(inp, out)
    print(json.dumps({k: v for k, v in res.items() if k != "errors"}, ensure_ascii=False))
    for e in res["errors"][:30]:
        print(" -", e)
