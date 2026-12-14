"""E06-proto: greedy bottom-left trên hình học chính xác bằng no-fit polygon (NFP), không raster.

Căn cứ: R1 (Bennell & Oliveira 2008, tutorial hình học nesting: NFP, inner-fit polygon, vị trí khả thi = IFP trừ hợp NFP),
R2 (Burke et al. 2006, BL trên NFP). Thực hành: NFP = A ⊕ (−B) tính bằng tổng Minkowski của Clipper (pyclipper, MIT).
Động cơ (A04/E04): raster res 4 làm phình diện tích mảnh 9–14% trong pha tìm kiếm; NFP chính xác chỉ phình đúng khe g.

An toàn: A được phình g + SAFETY bằng shapely buffer với quad_segs an toàn (đỉnh nằm trên cung, dây cung lệch <= 0,9·SAFETY)
⇒ mọi điểm biên NFP cách thật >= g + 0,1·SAFETY; sai số làm tròn số nguyên Clipper (1/SCALE mm) << 0,1·SAFETY.
Kết quả luôn được validator chính xác kiểm lại.

Dùng: python nfp_blf.py <nesting_dir> <input.json> <budget_s> [order=area]
"""
import json
import math
import sys
import time

import numpy as np
import pyclipper
from shapely.geometry import Polygon

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
import solver  # noqa: E402
from solver import GAP, SAFETY, candidate_angles, safe_quad_segs  # noqa: E402

SCALE = 10000.0  # 1e-4 mm


def to_int(pts):
    return [(int(round(x * SCALE)), int(round(y * SCALE))) for x, y in pts]


class Ori:
    def __init__(self, ti, verts, angle):
        th = math.radians(angle)
        c, s = math.cos(th), math.sin(th)
        v = verts @ np.array([[c, s], [-s, c]])
        v = v - v.min(axis=0)
        self.ti, self.angle, self.local = ti, angle, v
        self.w, self.h = float(v[:, 0].max()), float(v[:, 1].max())
        poly = Polygon(v)
        if not poly.exterior.is_ccw:
            poly = Polygon(v[::-1])
        rb = GAP + SAFETY
        infl = poly.buffer(rb, quad_segs=safe_quad_segs(rb))
        self.infl = to_int(list(infl.exterior.coords)[:-1])  # A phình (vật cản)
        self.neg = [(-x, -y) for x, y in to_int(list(poly.exterior.coords)[:-1])]  # −B (mảnh đang đặt)


class NFPCache:
    def __init__(self):
        self.c = {}
        self.calls = 0

    def get(self, a, b):
        key = (id(a), id(b))
        r = self.c.get(key)
        if r is None:
            self.calls += 1
            sweep = pyclipper.MinkowskiSum(b.neg, a.infl, True)
            q0 = b.neg[0]
            fill = [(x + q0[0], y + q0[1]) for x, y in a.infl]
            pc = pyclipper.Pyclipper()
            pc.AddPaths(sweep, pyclipper.PT_SUBJECT, True)
            pc.AddPath(fill, pyclipper.PT_CLIP, True)
            r = pc.Execute(pyclipper.CT_UNION, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO)
            bb = np.array([p for poly in r for p in poly])
            r = (r, bb.min(axis=0), bb.max(axis=0))
            self.c[key] = r
        return r


class NFPPacker:
    def __init__(self, inp, back=800.0):
        self.L, self.W = float(inp["L"]), float(inp["W"])
        self.back = back
        self.types = []
        for ti, p in enumerate(inp["pieces"]):
            verts = np.asarray(p["vertices"], float)
            oris = [Ori(ti, verts, a) for a in candidate_angles(verts, 0)]
            self.types.append({"id": p["id"], "qty": p["quantity"], "verts": verts,
                               "area": Polygon(verts).area, "oris": oris})
        self.cache = NFPCache()
        self.deadline = None
        self.hit_deadline = False

    def _feasible_best(self, placed, t, xlo):
        """placed: list (ori, ox, oy). Trả (key, ori, ox, oy) tốt nhất với ox >= xlo, hoặc None."""
        best = None
        S = SCALE
        for o in t["oris"]:
            if self.deadline and time.time() > self.deadline:
                self.hit_deadline = True
                return best
            x0, x1 = max(0.0, xlo), self.L - o.w
            y0, y1 = 0.0, self.W - o.h
            if x1 < x0 or y1 < y0:
                continue
            ifp = [(int(math.ceil(x0 * S)), int(math.ceil(y0 * S))), (int(math.floor(x1 * S)), int(math.ceil(y0 * S))),
                   (int(math.floor(x1 * S)), int(math.floor(y1 * S))), (int(math.ceil(x0 * S)), int(math.floor(y1 * S)))]
            pc = pyclipper.Pyclipper()
            pc.AddPath(ifp, pyclipper.PT_SUBJECT, True)
            nclip = 0
            for (a, ax, ay) in placed:
                polys, mn, mx = self.cache.get(a, o)
                dx, dy = int(round(ax * S)), int(round(ay * S))
                if mx[0] + dx < ifp[0][0] or mn[0] + dx > ifp[1][0] or mx[1] + dy < ifp[0][1] or mn[1] + dy > ifp[2][1]:
                    continue
                for poly in polys:
                    pc.AddPath([(x + dx, y + dy) for x, y in poly], pyclipper.PT_CLIP, True)
                nclip += 1
            free = pc.Execute(pyclipper.CT_DIFFERENCE, pyclipper.PFT_NONZERO, pyclipper.PFT_NONZERO) if nclip else [ifp]
            if not free:
                continue
            pts = np.array([p for poly in free for p in poly], dtype=np.float64) / S
            key = (pts[:, 0] + o.w) * 1e4 + pts[:, 1]
            i = int(np.argmin(key))
            cand = (float(key[i]), o, float(pts[i, 0]), float(pts[i, 1]))
            if best is None or cand[0] < best[0]:
                best = cand
        return best

    def run(self, n_target, order="area", deadline=None, rng=None):
        self.deadline, self.hit_deadline = deadline, False
        keys = {ti: t["area"] * (rng.uniform(0.6, 1.4) if order == "random" else 1.0) for ti, t in enumerate(self.types)}
        placed_all = []  # (ori, ox, oy, s)
        sets = {}
        frontier = 0.0
        for s in range(n_target):
            its = sorted([ti for ti, t in enumerate(self.types) for _ in range(t["qty"])], key=lambda ti: -keys[ti])
            ok = True
            for ti in its:
                t = self.types[ti]
                xlo = frontier - self.back
                near = [(o, x, y) for (o, x, y, _) in placed_all if x + o.w >= xlo - 1e-9 - max(oo.w for oo in t["oris"])]
                b = self._feasible_best(near, t, xlo)
                if b is None and not self.hit_deadline:
                    b = self._feasible_best([(o, x, y) for (o, x, y, _) in placed_all], t, 0.0)
                if self.hit_deadline or b is None:
                    ok = False
                    break
                _, o, x, y = b
                placed_all.append((o, x, y, s))
                sets.setdefault(s, []).append((o, x, y))
                frontier = max(frontier, x + o.w)
            if not ok:
                placed_all = [p for p in placed_all if p[3] != s]
                sets.pop(s, None)
                break
        return sets

    def to_output(self, sets):
        out = []
        for k, s in enumerate(sorted(sets)):
            for (o, x, y) in sets[s]:
                v = self.types[o.ti]["verts"]
                th = math.radians(o.angle)
                c, sn = math.cos(th), math.sin(th)
                w = v @ np.array([[c, sn], [-sn, c]])
                w = w - w.min(axis=0) + np.array([x, y])
                out.append({"set_id": k + 1, "piece_id": self.types[o.ti]["id"], "vertices": w.tolist()})
        return {"placements": out}


def main():
    inp_path, budget = sys.argv[2], float(sys.argv[3])
    order = sys.argv[4] if len(sys.argv) > 4 else "area"
    from validator import check, upper_bound, validate_input
    t0 = time.time()
    inp = json.load(open(inp_path))
    U = upper_bound(validate_input(inp))
    pk = NFPPacker(inp)
    sets = pk.run(U, order, t0 + budget, np.random.default_rng(0))
    t_run = time.time() - t0
    out = pk.to_output(sets)
    r = check(inp, out)
    print(json.dumps(dict(file=inp_path.replace("\\", "/").split("/")[-1], mode="nfp", n=r["n_strict"], valid=r["valid"],
                          errors=r["errors"][:3], U=U, t_run=round(t_run, 1), nfp_calls=pk.cache.calls,
                          hit_deadline=pk.hit_deadline)), flush=True)


if __name__ == "__main__":
    main()
