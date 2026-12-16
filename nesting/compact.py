"""Nén chính xác (vector) và nhồi thêm bộ.

Sau khi xếp bằng lưới, các mảnh cách nhau xa hơn mức 1 mm cần thiết (do raster bảo thủ).
Bước này trượt từng mảnh sang trái / xuống dưới bằng hình học chính xác (shapely)
cho đến khi khoảng cách tới hàng xóm chỉ còn GAP + SAFETY, rồi dùng phần vải được giải phóng
để thử xếp thêm bộ mới.
"""
import math
import time

import numpy as np
import shapely
from shapely import contains_xy
from shapely.geometry import Point, Polygon

from solver import GAP, SAFETY, circle_cover, safe_quad_segs

MIN_D = GAP + SAFETY
MAX_STEP = 8.0
MAX_MOVE = 600.0


class Layout:
    def __init__(self, pk):
        self.pk = pk
        self.L, self.W = pk.L, pk.W
        self.sets = []  # sid cho từng mảnh
        self.oris = []
        self.pos = []  # (ox, oy) góc dưới-trái bbox
        self.geoms = []
        self.rad = []

    @classmethod
    def from_full(cls, pk, full):
        lay = cls(pk)
        for k, s in enumerate(sorted(full)):
            lay.add_set(k, full[s], pk.res)
        return lay

    @classmethod
    def from_mm(cls, pk, full_mm):
        """Từ kết quả Packer.run_inc (tọa độ mm)."""
        lay = cls(pk)
        for k, s in enumerate(sorted(full_mm)):
            lay.add_set(k, full_mm[s], 1.0)
        return lay

    def n_sets(self):
        return len(set(self.sets))

    def add_set(self, sid, pieces, res):
        for (ori, cx, cy) in pieces:
            self.sets.append(sid)
            self.oris.append(ori)
            self.pos.append([cx * res, cy * res])
            self.rad.append(ori.ptype["radius"] or 0.0)
            self.geoms.append(self._geom(ori, cx * res, cy * res))

    @staticmethod
    def _geom(ori, ox, oy):
        if ori.local is None:
            r = ori.ptype["radius"]
            return Point(ox + r, oy + r)
        return Polygon(ori.local + np.array([ox, oy]))

    def bboxes(self):
        b = np.array([o_bbox for o_bbox in shapely.bounds(np.array(self.geoms))])
        r = np.array(self.rad)
        b[:, 0] -= r
        b[:, 1] -= r
        b[:, 2] += r
        b[:, 3] += r
        return b

    def ok(self, i, g, ox, oy, cand):
        ori = self.oris[i]
        if ox < 0 or oy < 0 or ox + ori.w > self.L or oy + ori.h > self.W:
            return False
        if len(cand) == 0:
            return True
        d = shapely.distance(g, self._garr[cand]) - self.rad[i] - self._rarr[cand]
        return bool(np.all(d >= MIN_D))

    def compact(self, passes=4, deadline=None):
        n = len(self.geoms)
        if n == 0:
            return
        for p in range(passes):
            for axis in (0, 1):
                bb = self.bboxes()
                order = np.argsort(bb[:, axis])
                self._garr = np.array(self.geoms, dtype=object)
                self._rarr = np.array(self.rad)
                for i in order:
                    if deadline and time.monotonic() > deadline:
                        return
                    self._slide(i, axis, bb)

    def _slide(self, i, axis, bb):
        ox, oy = self.pos[i]
        x0, y0, x1, y1 = bb[i]
        # vùng quét theo hướng trượt
        if axis == 0:
            lo = (x0 - MAX_MOVE - 2, y0 - 2, x1 + 2, y1 + 2)
        else:
            lo = (x0 - 2, y0 - MAX_MOVE - 2, x1 + 2, y1 + 2)
        m = (bb[:, 0] <= lo[2]) & (bb[:, 2] >= lo[0]) & (bb[:, 1] <= lo[3]) & (bb[:, 3] >= lo[1])
        m[i] = False
        cand = np.nonzero(m)[0]
        ori = self.oris[i]
        total, step = 0.0, 1.0
        limit = min(MAX_MOVE, ox if axis == 0 else oy)
        best_g = None
        while step > 0.01 and total < limit:
            d = min(total + step, limit)
            nx, ny = (ox - d, oy) if axis == 0 else (ox, oy - d)
            g = self._geom(ori, nx, ny)
            if self.ok(i, g, nx, ny, cand):
                total, best_g = d, g
                step = min(step * 2, MAX_STEP)
            else:
                step /= 2
        if best_g is not None:
            nx, ny = (ox - total, oy) if axis == 0 else (ox, oy - total)
            self.pos[i] = [nx, ny]
            self.geoms[i] = best_g
            self._garr[i] = best_g
            # cập nhật bbox để các mảnh sau thấy đúng vị trí mới
            r = self.rad[i]
            b = best_g.bounds
            bb[i] = (b[0] - r, b[1] - r, b[2] + r, b[3] + r)

    def raster(self):
        """Lưới chiếm chỗ (bảo thủ) từ vị trí chính xác hiện tại, dùng để xếp thêm."""
        pk = self.pk
        res, P = pk.res, pk.P
        grid = np.zeros((pk.gy, pk.gx), np.float32)
        buf = GAP / 2 + SAFETY + res * math.sqrt(2) / 2
        frontier = P
        qs = safe_quad_segs(buf)
        for g, r in zip(self.geoms, self.rad):
            if r:  # hình tròn: mặt nạ chính xác (P0: buffer quad_segs=8 thiếu phủ tới ~1 mm khi r=200)
                shape = None
                cx, cy = g.x, g.y
                bx0, by0, bx1, by1 = cx - r - buf, cy - r - buf, cx + r + buf, cy + r + buf
            else:
                shape = g.buffer(buf, quad_segs=qs)
                bx0, by0, bx1, by1 = shape.bounds
            c0 = max(0, int(math.floor(bx0 / res)) + P - 1)
            c1 = min(pk.gx, int(math.ceil(bx1 / res)) + P + 1)
            r0 = max(0, int(math.floor(by0 / res)) + P - 1)
            r1 = min(pk.gy, int(math.ceil(by1 / res)) + P + 1)
            xs = (np.arange(c0, c1) - P + 0.5) * res
            ys = (np.arange(r0, r1) - P + 0.5) * res
            X, Y = np.meshgrid(xs, ys)
            cover = circle_cover(X, Y, cx, cy, r + buf) if shape is None else contains_xy(shape, X, Y)
            grid[r0:r1, c0:c1] += cover
            frontier = max(frontier, c1)
        return grid, frontier

    def to_output(self):
        # đánh số lại set_id liên tục 1..n
        ids = {s: k + 1 for k, s in enumerate(sorted(set(self.sets)))}
        out = []
        for s, ori, (ox, oy) in zip(self.sets, self.oris, self.pos):
            d = {"set_id": ids[s], "piece_id": ori.ptype["id"]}
            d.update(ori.place(ox, oy))
            out.append(d)
        return {"placements": out}

    def used_length(self):
        if not self.geoms:
            return 0.0
        return float(self.bboxes()[:, 2].max())


def improve(pk, full, deadline, rng=None, verbose=False):
    """Nén rồi thử nhồi thêm bộ, lặp đến khi không thêm được hoặc hết giờ."""
    return improve_layout(pk, Layout.from_full(pk, full), deadline, rng, verbose)


def improve_layout(pk, lay, deadline, rng=None, verbose=False):
    lay.compact(deadline=deadline)
    next_sid = lay.n_sets()
    while time.monotonic() < deadline:
        grid, frontier = lay.raster()
        added = None
        for beta in (1.0, 0.5, 1.5):
            pk.beta = beta
            new = pk.run(1, "area", deadline, rng, 1, grid=grid.copy(), frontier0=frontier)
            if new:
                added = next(iter(new.values()))
                break
        if not added:
            break
        lay.add_set(next_sid, added, pk.res)
        next_sid += 1
        if verbose:
            print(f"  + thêm được bộ thứ {lay.n_sets()}", flush=True)
        lay.compact(passes=2, deadline=deadline)
    return lay
