"""Solver xếp rập (2D irregular nesting) cho đề IT Hackathon 2026.

Ý tưởng:
  1. Mỗi loại mảnh được xoay sẵn theo một số góc ứng viên.
  2. Raster bảo thủ: mỗi mảnh được nới (buffer) thêm g/2 + biên an toàn + nửa đường chéo ô lưới,
     rồi đánh dấu mọi ô có tâm nằm trong. Hai mặt nạ không chồng nhau => hai mảnh thật cách nhau > g.
     Vì vậy mọi vị trí tìm trên lưới đều hợp lệ khi kiểm bằng hình học vector chính xác.
  3. Bottom-Left Fill: với mỗi mảnh (lớn trước), tìm vị trí trái nhất / thấp nhất mà mặt nạ không đụng,
     dùng tương quan FFT trên cửa sổ quanh "mặt trước" đang xếp.
  4. Nếu một mảnh không xếp được, cả bộ chứa nó bị bỏ (gỡ khỏi lưới) để không có bộ dở dang.
  5. Thử nhiều cấu hình (độ phân giải, thứ tự), giữ lời giải nhiều bộ nhất trong giới hạn thời gian.

Dùng:  python solver.py input.json output.json [--time 100]
"""
import time

T_ENTRY = time.time()  # mốc thời gian end-to-end: lấy trước khi nạp numpy/scipy/shapely

import argparse
import json
import math
import multiprocessing as mp
import os
import queue
import sys

# Giới hạn luồng BLAS trước khi nạp numpy: tránh mỗi tiến trình con giữ bộ đệm cho mọi nhân CPU
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np
from scipy.ndimage import binary_dilation
from scipy.fft import irfft2, next_fast_len, rfft2
from shapely import contains_xy
from shapely.affinity import rotate as shp_rotate
from shapely.geometry import Point, Polygon

GAP = 1.0
FFT_WORKERS = -1  # trong pool song song đặt = 1 để tránh quá tải CPU
SAFETY = 0.02  # mm, biên an toàn lớn hơn nhiều so với eps 1e-6 của checker


def safe_quad_segs(rb, tol=0.9 * SAFETY):
    """Số đoạn mỗi góc phần tư cho buffer của GEOS sao cho dây cung lệch vào trong cung thật <= tol.
    GEOS đặt đỉnh trên cung tròn bán kính rb, dây cung nằm trong => vùng buffer chứa offset thật
    bán kính rb - sagitta, sagitta = rb(1 - cos(pi / (4q))). Chọn q để sagitta <= tol < SAFETY;
    khi đó mặt nạ vẫn phủ mọi tâm ô cách hình thật <= g/2 + h*sqrt(2)/2 (điều kiện của lập luận raster)."""
    if rb <= tol:
        return 8
    return max(8, int(math.ceil(math.pi / (4 * math.acos(1 - tol / rb)))))


def circle_cover(X, Y, cx, cy, rad):
    """Mặt nạ chính xác cho hình tròn đã nới: tâm ô cách tâm tròn <= rad (không xấp xỉ đa giác)."""
    return (X - cx) ** 2 + (Y - cy) ** 2 <= rad * rad


def poly_area(v):
    x, y = v[:, 0], v[:, 1]
    return abs(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2


class Orientation:
    """Một loại mảnh ở một góc xoay cụ thể, đã chuẩn hóa để góc dưới-trái bbox = (0, 0)."""

    def __init__(self, ptype, angle_deg, res):
        self.ptype = ptype
        self.angle = angle_deg
        if ptype["circle"]:
            r = ptype["radius"]
            self.local = None
            self.w = self.h = 2.0 * r
            buf = r + GAP / 2 + SAFETY + res * math.sqrt(2) / 2 + 0.01
            shape = None  # mặt nạ tròn tính chính xác bên dưới (P0: buffer quad_segs=32 thiếu phủ khi r lớn)
        else:
            th = math.radians(angle_deg)
            c, s = math.cos(th), math.sin(th)
            v = ptype["verts"] @ np.array([[c, s], [-s, c]])
            mn = v.min(axis=0)
            v = v - mn
            self.local = v
            self.w, self.h = v[:, 0].max(), v[:, 1].max()
            buf = GAP / 2 + SAFETY + res * math.sqrt(2) / 2
            shape = Polygon(v).buffer(buf, quad_segs=safe_quad_segs(buf))
        # mặt nạ: ô (i, j) có tâm ((i+0.5)res, (j+0.5)res) tính từ gốc mặt nạ = -pad*res
        self.pad = int(math.ceil((GAP / 2 + SAFETY + res) / res)) + 2
        nx = int(math.ceil(self.w / res)) + 2 * self.pad + 1
        ny = int(math.ceil(self.h / res)) + 2 * self.pad + 1
        xs = (np.arange(nx) + 0.5 - self.pad) * res
        ys = (np.arange(ny) + 0.5 - self.pad) * res
        X, Y = np.meshgrid(xs, ys)  # shape (ny, nx)
        if shape is None:
            mask = circle_cover(X, Y, self.w / 2, self.h / 2, buf)
        else:
            mask = contains_xy(shape, X, Y)
        # cắt bớt hàng/cột rỗng ở rìa nhưng giữ đúng pad
        self.mask = mask.astype(np.float32)
        # vành tiếp xúc: các ô ngay ngoài mặt nạ, dùng để chấm điểm độ ôm sát
        ring = binary_dilation(mask, iterations=1) & ~mask
        self.ring = ring.astype(np.float32)
        self.ring_len = float(ring.sum())
        self.mh, self.mw = self.mask.shape
        self.area_cells = float(mask.sum())

    def place(self, ox, oy):
        """Tọa độ chính xác của mảnh khi góc dưới-trái bbox ở (ox, oy)."""
        if self.local is None:
            r = self.ptype["radius"]
            return {"center": [ox + r, oy + r]}
        th = math.radians(self.angle)
        c, s = math.cos(th), math.sin(th)
        # tính lại từ đỉnh gốc để giữ đúng thứ tự đỉnh
        v = self.ptype["verts"] @ np.array([[c, s], [-s, c]])
        v = v - v.min(axis=0) + np.array([ox, oy])
        return {"vertices": v.tolist()}


def candidate_angles(verts, n_extra):
    """Các góc thử: bội 90°, góc làm hình chữ nhật bao nhỏ nhất, và một số góc đều thêm."""
    angs = {0.0, 90.0, 180.0, 270.0}
    if verts is not None:
        mrr = Polygon(verts).minimum_rotated_rectangle
        c = np.asarray(mrr.exterior.coords)
        d = c[1] - c[0]
        a = -math.degrees(math.atan2(d[1], d[0]))
        for k in range(4):
            angs.add(round((a + 90 * k) % 360, 9))
    for k in range(n_extra):
        angs.add(round(360.0 * (k + 0.5) / n_extra, 9))
    return sorted(angs)


class Packer:
    def __init__(self, inp, res, n_extra_angles, back_mm):
        self.L, self.W = inp["L"], inp["W"]
        self.res = res
        self.back = int(back_mm / res)
        self.types = []
        for p in inp["pieces"]:
            circle = "radius" in p
            verts = None if circle else np.asarray(p["vertices"], float)
            area = math.pi * p["radius"] ** 2 if circle else poly_area(verts)
            t = {"id": p["id"], "qty": p["quantity"], "circle": circle,
                 "radius": p.get("radius"), "verts": verts, "area": area}
            angs = [0.0] if circle else candidate_angles(verts, n_extra_angles)
            t["oris"] = [Orientation(t, a, res) for a in angs]
            self.types.append(t)
        self.set_area = sum(t["qty"] * t["area"] for t in self.types)
        self.maxpad = max(o.pad for t in self.types for o in t["oris"])
        P = self.maxpad + 2
        self.P = P
        self.gx = int(math.floor(self.L / res)) + 2 * P + 2
        self.gy = int(math.floor(self.W / res)) + 2 * P + 2
        self.beta = 0.0
        # tường: các ô nằm ngoài tấm vải (tính là "tiếp xúc" để mảnh ôm mép vải)
        self.wall = np.ones((self.gy, self.gx), np.float32)
        self.wall[P:P + int(self.W / res), P:P + int(self.L / res)] = 0
        self.maxmw = max(o.mw for t in self.types for o in t["oris"])
        self.maxmh = max(o.mh for t in self.types for o in t["oris"])
        self.WW = min(self.gx, self.back + self.maxmw + 4)
        self.F = (next_fast_len(self.gy, real=True), next_fast_len(self.WW, real=True))
        self._specs = {}
        self.deadline = None
        self.hit_deadline = False

    def _spec(self, ori, which):
        """Phổ FFT (liên hợp) của mặt nạ/vành, tính một lần cho mỗi góc xoay."""
        key = (id(ori), which)
        sp = self._specs.get(key)
        if sp is None:
            arr = ori.mask if which == "m" else ori.ring
            sp = np.conj(rfft2(arr, s=self.F, workers=FFT_WORKERS)).astype(np.complex64)
            self._specs[key] = sp
        return sp

    def _eval_window(self, grid, t, x0, best):
        res, P, beta = self.res, self.P, self.beta
        WW = self.WW
        G = rfft2(grid[:, x0:x0 + WW], s=self.F, workers=FFT_WORKERS)
        if beta > 0:
            src = (grid[:, x0:x0 + WW] > 0.5).astype(np.float32) + self.wall[:, x0:x0 + WW]
            S = rfft2(src, s=self.F, workers=FFT_WORKERS)
        for ori in t["oris"]:
            if self.deadline and time.time() > self.deadline:  # hết giờ giữa lúc quét: dừng ngay
                self.hit_deadline = True
                return best
            max_cx = int(math.floor((self.L - ori.w) / res + 1e-9))
            max_cy = int(math.floor((self.W - ori.h) / res + 1e-9))
            if max_cx < 0 or max_cy < 0:
                continue
            ny, nx = self.gy - ori.mh + 1, WW - ori.mw + 1
            # E01b: chỉ xử lý vùng chỉ số hợp lệ (0 <= cx <= max_cx, 0 <= cy <= max_cy). Giá trị và thứ tự hàng-cột
            # trong vùng giữ nguyên nên argmin/argmax cho cùng vị trí như khi xử lý cả cửa sổ (kiểm bằng parity.py).
            off = ori.pad - P
            i0, i1 = max(0, -off - x0), min(nx, max_cx - off - x0 + 1)
            j0, j1 = max(0, -off), min(ny, max_cy - off + 1)
            if i0 >= i1 or j0 >= j1:
                continue
            conf = irfft2(G * self._spec(ori, "m"), s=self.F, workers=FFT_WORKERS)[j0:j1, i0:i1]
            # conf[j, i]: va chạm khi gốc mặt nạ ở hàng j0+j, cột x0+i0+i  =>  cx = x0+i0+i+pad-P
            ok = conf < 0.5
            if not ok.any():
                continue
            cols = np.arange(i0, i1) + x0 + off
            rows = np.arange(j0, j1) + off
            if beta > 0:
                touch = irfft2(S * self._spec(ori, "r"), s=self.F, workers=FFT_WORKERS)[j0:j1, i0:i1]
                # điểm = mép phải (mm) - beta * độ dài tiếp xúc (mm) + chút ưu tiên thấp
                val = (cols[None, :] * res + ori.w) - beta * touch * res + 1e-3 * rows[:, None]
                val = np.where(ok, val, np.inf)
                k = int(np.argmin(val))
                rj, ci = divmod(k, i1 - i0)
                score = (float(val[rj, ci]), 0)
            else:
                ci = int(np.argmax(ok.any(axis=0)))
                rj = int(np.argmax(ok[:, ci]))
                score = (cols[ci] * res + ori.w, rows[rj])
            if best is None or score < best[0]:
                best = (score, ori, int(cols[ci]), int(rows[rj]))
        return best

    def find(self, grid, t, frontier, full):
        best = None
        if full:
            step = self.WW - self.maxmw
            x0 = 0
            while True:
                xx = min(x0, self.gx - self.WW)
                best = self._eval_window(grid, t, xx, best)
                if xx >= self.gx - self.WW:
                    break
                x0 += step
        else:
            x0 = min(max(0, frontier - self.back), self.gx - self.WW)
            best = self._eval_window(grid, t, x0, best)
        return best

    def run(self, n_target, order="area", deadline=None, rng=None, group=1, grid=None, frontier0=None):
        """Xếp tối đa n_target bộ. Có thể bắt đầu từ lưới đã có sẵn mảnh (grid)."""
        res, P = self.res, self.P
        self.hit_deadline = False
        self.deadline = deadline
        if grid is None:
            grid = np.zeros((self.gy, self.gx), np.float32)
        # xếp theo nhóm `group` bộ một lần; trong nhóm, mảnh lớn trước
        if order == "random":
            keys = {ti: self.types[ti]["area"] * rng.uniform(0.6, 1.4) for ti in range(len(self.types))}
        elif order == "bylen":
            keys = {ti: max(self.types[ti]["oris"][0].w, self.types[ti]["oris"][0].h) for ti in range(len(self.types))}
        else:
            keys = {ti: self.types[ti]["area"] for ti in range(len(self.types))}

        def items_by_group():
            # sinh lười từng nhóm (P0: tránh list U*qty phần tử khi cận trên U rất lớn); thứ tự giống hệt
            # B0: sort ổn định theo (s // group, -key)
            for s0 in range(0, n_target, group):
                its = [(s, ti) for s in range(s0, min(s0 + group, n_target))
                       for ti, t in enumerate(self.types) for _ in range(t["qty"])]
                its.sort(key=lambda it: -keys[it[1]])
                yield from its
                if stop:
                    return

        stop = False
        dropped = set()
        placed = {}  # s -> list of (ori, cx, cy)
        frontier = P if frontier0 is None else frontier0  # cột phải nhất đã dùng (ô lưới)
        for (s, ti) in items_by_group():
            if s in dropped:
                continue
            if deadline and time.time() > deadline:
                # P0: hết giờ thì vẫn trả các bộ đã hoàn chỉnh (B0 trả None, vứt cả lời giải)
                self.hit_deadline = True
                break
            t = self.types[ti]
            best = self.find(grid, t, frontier, full=False)
            if best is None and not self.hit_deadline:
                # cuối tấm: quét toàn bộ để lấp lỗ trống phía sau
                best = self.find(grid, t, frontier, full=True)
            if self.hit_deadline:
                break  # kết quả quét dở không đáng tin: không đặt, không gỡ bộ
            if best is None:
                # bỏ cả bộ s
                dropped.add(s)
                for (ori, cx, cy) in placed.pop(s, []):
                    gx0, gy0 = cx - ori.pad + P, cy - ori.pad + P
                    grid[gy0:gy0 + ori.mh, gx0:gx0 + ori.mw] -= ori.mask
                # tấm đã đầy: không mở thêm nhóm bộ mới (tránh quét vô ích)
                stop = True
                continue
            _, ori, cx, cy = best
            gx0, gy0 = cx - ori.pad + P, cy - ori.pad + P
            grid[gy0:gy0 + ori.mh, gx0:gx0 + ori.mw] += ori.mask
            placed.setdefault(s, []).append((ori, cx, cy))
            frontier = max(frontier, gx0 + ori.mw)
        # chỉ giữ bộ đủ mảnh
        need = sum(t["qty"] for t in self.types)
        full = {s: v for s, v in placed.items() if len(v) == need}
        return full

    # --- E07: nén chính xác từng mảnh ngay khi đặt (R3 Alg.5 Construct+Compact; xem docs/05 E07) ---
    def _cover_exact(self, g):
        """Mặt nạ lưới của hình chính xác g ở vị trí bất kỳ: ô có tâm cách g <= g/2 + SAFETY + h√2/2 (như Layout.raster)."""
        res, P = self.res, self.P
        buf = GAP / 2 + SAFETY + res * math.sqrt(2) / 2
        shape = g.buffer(buf, quad_segs=safe_quad_segs(buf))
        bx0, by0, bx1, by1 = shape.bounds
        c0 = max(0, int(math.floor(bx0 / res)) + P - 1)
        c1 = min(self.gx, int(math.ceil(bx1 / res)) + P + 1)
        r0 = max(0, int(math.floor(by0 / res)) + P - 1)
        r1 = min(self.gy, int(math.ceil(by1 / res)) + P + 1)
        xs = (np.arange(c0, c1) - P + 0.5) * res
        ys = (np.arange(r0, r1) - P + 0.5) * res
        X, Y = np.meshgrid(xs, ys)
        return r0, r1, c0, c1, contains_xy(shape, X, Y).astype(np.float32)

    @staticmethod
    def _slide_exact(ori, ox, oy, axis, geoms, boxes):
        """Trượt mảnh sang trái (axis 0) / xuống (axis 1) tới khi khoảng cách chính xác tới mảnh khác còn GAP + SAFETY."""
        import shapely
        g = Polygon(ori.local + np.array([ox, oy]))
        x0, y0, x1, y1 = g.bounds
        M = 600.0
        lo = (x0 - M - 2, y0 - 2, x1 + 2, y1 + 2) if axis == 0 else (x0 - 2, y0 - M - 2, x1 + 2, y1 + 2)
        cand = []
        if len(boxes):  # boxes: mảng (n, 4), geoms: mảng object (n,) — giữ sẵn, không dựng lại mỗi lần (tránh O(n²))
            B = boxes
            m = (B[:, 0] <= lo[2]) & (B[:, 2] >= lo[0]) & (B[:, 1] <= lo[3]) & (B[:, 3] >= lo[1])
            cand = geoms[m]
        total, step = 0.0, 1.0
        limit = min(M, ox if axis == 0 else oy)
        best = None
        while step > 0.01 and total < limit:
            d = min(total + step, limit)
            nx, ny = (ox - d, oy) if axis == 0 else (ox, oy - d)
            gg = Polygon(ori.local + np.array([nx, ny]))
            if len(cand) == 0 or bool(np.all(shapely.distance(gg, cand) >= GAP + SAFETY)):
                total, best = d, (nx, ny, gg)
                step = min(step * 2, 8.0)
            else:
                step /= 2
        return (ox, oy, g) if best is None else best

    def run_inc(self, n_target, order="area", deadline=None, rng=None, group=1, init=None):
        """Như run() nhưng mỗi mảnh vừa đặt được trượt chính xác trái/xuống/trái rồi đóng dấu lại lưới bằng hình thật.
        Trả {s: [(ori, ox_mm, oy_mm), ...]} chỉ gồm bộ đủ mảnh (tọa độ mm, không phải ô lưới).
        init (E12): bản ghi (s, ori, ox, oy, stamp, geom) giữ cố định, đóng dấu trước; bộ mới đánh số tiếp theo.
        self.last_recs: bản ghi các bộ đủ mảnh của lần chạy này (dùng cho ruin & recreate)."""
        self.last_recs = []
        if any(t["circle"] for t in self.types):  # chưa hỗ trợ trượt hình tròn: dùng run() gốc
            full = self.run(n_target, order, deadline, rng, group)
            return {s: [(o, cx * self.res, cy * self.res) for (o, cx, cy) in v] for s, v in full.items()}
        P = self.P
        self.hit_deadline = False
        self.deadline = deadline
        grid = np.zeros((self.gy, self.gx), np.float32)
        if order == "random":
            keys = {ti: self.types[ti]["area"] * rng.uniform(0.6, 1.4) for ti in range(len(self.types))}
        elif order == "bylen":
            keys = {ti: max(self.types[ti]["oris"][0].w, self.types[ti]["oris"][0].h) for ti in range(len(self.types))}
        else:
            keys = {ti: self.types[ti]["area"] for ti in range(len(self.types))}
        stop = False

        def items_by_group():
            for s0 in range(s_start, n_target, group):
                its = [(s, ti) for s in range(s0, min(s0 + group, n_target))
                       for ti, t in enumerate(self.types) for _ in range(t["qty"])]
                its.sort(key=lambda it: -keys[it[1]])
                yield from its
                if stop:
                    return

        dropped = set()
        placed = {}  # s -> list of (ori, ox, oy, stamp, idx)
        cap = 1024
        G = np.empty(cap, dtype=object)  # hình chính xác đã đặt
        B = np.empty((cap, 4))           # bbox tương ứng
        nb = 0
        frontier = P
        s_start = 0

        def push(g_):
            nonlocal G, B, nb, cap
            if nb == cap:
                cap *= 2
                G2, B2 = np.empty(cap, dtype=object), np.empty((cap, 4))
                G2[:nb], B2[:nb] = G[:nb], B[:nb]
                G, B = G2, B2
            G[nb] = g_
            B[nb] = g_.bounds
            nb += 1

        for (s0_, o_, x_, y_, st_, g_) in (init or []):
            grid[st_[0]:st_[1], st_[2]:st_[3]] += st_[4]
            placed.setdefault(s0_, []).append((o_, x_, y_, st_, nb))
            push(g_)
            frontier = max(frontier, st_[3])
            s_start = max(s_start, s0_ + 1)
        for (s, ti) in items_by_group():
            if s in dropped:
                continue
            if deadline and time.time() > deadline:
                self.hit_deadline = True
                break
            t = self.types[ti]
            best = self.find(grid, t, frontier, full=False)
            if best is None and not self.hit_deadline:
                best = self.find(grid, t, frontier, full=True)
            if self.hit_deadline:
                break
            if best is None:
                dropped.add(s)
                alive = np.ones(nb, bool)
                for (_, _, _, (r0, r1, c0, c1, cov), idx) in placed.pop(s, []):
                    grid[r0:r1, c0:c1] -= cov
                    alive[idx] = False
                # gỡ khỏi mảng và đánh lại chỉ số trong placed
                remap = np.cumsum(alive) - 1
                k_ = int(alive.sum())
                G[:k_], B[:k_] = G[:nb][alive], B[:nb][alive]
                nb = k_
                placed = {k: [(o, x, y, st, int(remap[i])) for (o, x, y, st, i) in v] for k, v in placed.items()}
                stop = True
                continue
            _, ori, cx, cy = best
            ox, oy, g = cx * self.res, cy * self.res, None
            for axis in (0, 1, 0):
                ox, oy, g = self._slide_exact(ori, ox, oy, axis, G[:nb], B[:nb])
            stamp = self._cover_exact(g)
            r0, r1, c0, c1, cov = stamp
            grid[r0:r1, c0:c1] += cov
            placed.setdefault(s, []).append((ori, ox, oy, stamp, nb))
            push(g)
            frontier = max(frontier, c1)
        need = sum(t["qty"] for t in self.types)
        self.last_recs = [(s, o, x, y, st, G[i]) for s, v in placed.items() if len(v) == need for (o, x, y, st, i) in v]
        return {s: [(o, x, y) for (o, x, y, _, _) in v] for s, v in placed.items() if len(v) == need}

    def to_output_mm(self, full_mm):
        out = []
        for k, s in enumerate(sorted(full_mm)):
            for (ori, ox, oy) in full_mm[s]:
                d = {"set_id": k + 1, "piece_id": ori.ptype["id"]}
                d.update(ori.place(ox, oy))
                out.append(d)
        return {"placements": out}

    def to_output(self, full):
        out = []
        for k, s in enumerate(sorted(full)):
            for (ori, cx, cy) in full[s]:
                d = {"set_id": k + 1, "piece_id": ori.ptype["id"]}
                d.update(ori.place(cx * self.res, cy * self.res))
                out.append(d)
        return {"placements": out}


def ruin_recreate(pk, recs, deadline, rng, ub):
    """E11/E12 — ruin & recreate (R9, Schrimpf et al. 2000) cho đuôi bố cục: gỡ k ∈ [1, 3] bộ có mép phải lớn nhất, xếp lại
    bằng run_inc (thứ tự + beta ngẫu nhiên) từ phần giữ cố định; nhận nếu thêm bộ, hoặc cùng số bộ mà chiều dài dùng ngắn hơn."""
    def key(rs):
        return (len({r[0] for r in rs}), -max((r[2] + r[1].w for r in rs), default=0.0))

    best, tries, acc = recs, 0, 0
    pk.rr_t_acc = None  # chẩn đoán: thời điểm (epoch) lần nhận cuối
    while time.time() < deadline:
        right = {}
        for r in best:
            right[r[0]] = max(right.get(r[0], 0.0), r[2] + r[1].w)
        sets = sorted(right, key=right.get)
        if not sets:
            break
        k = int(rng.integers(1, min(3, len(sets)) + 1))
        ruined = set(sets[-k:])
        ids = {s: i for i, s in enumerate(sorted(s for s in right if s not in ruined))}
        keep = [(ids[r[0]],) + tuple(r[1:]) for r in best if r[0] not in ruined]
        pk.beta = float(rng.uniform(0.4, 1.6))
        pk.run_inc(ub, "random", deadline, rng, 1, init=keep)
        tries += 1
        if pk.hit_deadline:
            break
        if key(pk.last_recs) > key(best):
            best, acc = pk.last_recs, acc + 1
            pk.rr_t_acc = time.time()
    return best, tries, acc


def used_length(full, res):
    """res=None: tọa độ đã là mm (run_inc)."""
    r = 1.0 if res is None else res
    return max((cx * r + ori.w for v in full.values() for (ori, cx, cy) in v), default=0.0)


# Mặc định C2 từ 16/12/2026 (E20 holdout2 152 ca: 2.661 -> 2.900 bộ, +239 / 143 thắng / 0 thua / 9 hòa,
# WA −25,3%, hiệu suất TB 79,82%, 152/152 hợp lệ strict, RSS đỉnh 380 MB; xem docs/05_DECISION_LOG.md):
#   engine="sparrow" (mrr4 + wall_reclaim + sep=1.005 + conc=[0.01,0.01]); tự động rơi về C1 (inc+rr) nếu thiếu
#   spyrrow, vượt trần 3.000 mảnh, hoặc gặp hình tròn sát biên r=750.
# Tái lập C1 (raster+inc+rr): --override '{"engine": "raster"}'
# Tái lập B0-fixed:           --override '{"engine": "raster", "inc": false, "rr": false}'
DEFAULT_CFG = {
    "engine": "sparrow",
    "sp_orient": "mrr4",
    "sp_sep": 1.005,
    "sp_wall_reclaim": True,
    "sp_conc": [0.01, 0.01],
    "inc": True,
    "rr": True,
}
CFG_OVERRIDE = dict(DEFAULT_CFG)  # thí nghiệm: ép khóa cấu hình cho mọi lượt (--override '{"engine": "raster"}')


def random_config(rng, k):
    """Lượt 0 là cấu hình tốt nhất đã đo; các lượt sau lấy ngẫu nhiên quanh nó."""
    if k == 0:
        return dict(dict(res=4.0, extra=0, back=800, order="area", group=1, beta=1.0), **CFG_OVERRIDE)
    return _rand_cfg(rng)


def _rand_cfg(rng):
    c = dict(res=float(rng.choice([4.0, 4.0, 3.0])), extra=0, back=800,
                order="random", group=int(rng.choice([1, 1, 2])), beta=float(rng.uniform(0.4, 1.6)))
    c.update(CFG_OVERRIDE)  # rng đã rút đủ số lần như B0 => chuỗi ngẫu nhiên không đổi
    return c


def worker(args, report=None):
    """Một luồng tìm kiếm đa khởi tạo. report(kind, result) gửi checkpoint (lời giải hoàn chỉnh) sớm."""
    global FFT_WORKERS
    inp, wid, deadline, fftw = args[:4]
    if len(args) > 4:
        CFG_OVERRIDE.update(args[4])
    FFT_WORKERS = fftw
    from compact import Layout, improve, improve_layout
    rng = np.random.default_rng(1000 + wid)
    t_start = time.time()
    greedy_end = t_start + float(CFG_OVERRIDE.get("greedy_frac", 0.4)) * (deadline - t_start)  # E09: tỉ lệ thời gian greedy
    packers = {}
    best = None  # (n, -length, pk, full, cfg)
    k = wid
    run_times = []  # thời gian mỗi lượt greedy (gồm dựng Packer nếu có)
    guard = bool(CFG_OVERRIDE.get("greedy_guard"))
    gns, t_best = [], None  # chẩn đoán: n từng lượt greedy, thời điểm có bản greedy tốt nhất
    while time.time() < greedy_end or best is None:
        if time.time() > deadline and best is not None:
            break
        if guard and best is not None and time.time() + max(run_times) > greedy_end:
            break  # E03b: lượt mới nhiều khả năng vượt mốc greedy -> để thời gian cho improve
        t_run = time.time()
        cfg = random_config(rng, k)
        k += 1000
        key = (cfg["res"], cfg["extra"], cfg["back"])
        if key not in packers:
            packers[key] = Packer(inp, cfg["res"], cfg["extra"], cfg["back"])
        pk = packers[key]
        pk.beta = cfg["beta"]
        ub = int(inp["L"] * inp["W"] // pk.set_area)
        # P0: không còn "deadline + 15 s"; hết giờ thì run trả các bộ đã hoàn chỉnh
        inc = bool(cfg.get("inc"))
        if inc:  # E07: tọa độ mm
            full = pk.run_inc(ub, cfg["order"], deadline, rng, cfg["group"])
        else:
            full = pk.run(ub, cfg["order"], deadline, rng, cfg["group"])
        run_times.append(time.time() - t_run)
        gns.append(len(full))
        cand = (len(full), -used_length(full, None if inc else pk.res))
        if best is None or cand > best[:2]:
            best = (cand[0], cand[1], pk, full, cfg, list(pk.last_recs) if inc else None)
            t_best = round(time.time() - t_start, 1)
            if report is not None:  # checkpoint ngay khi có lời giải tốt hơn
                report("ckpt", (best[0], best[1], _out(pk, full, cfg), cfg))
        if pk.hit_deadline:
            break
    if best is None:
        return None
    n, negl, pk, full, cfg, recs = best
    diag = dict(g_runs=len(gns), g_ns=sorted(set(gns)), t_gbest=t_best)
    if report is not None:
        report("ckpt", (n, negl, _out(pk, full, cfg), cfg))
    if cfg.get("inc") and CFG_OVERRIDE.get("rr") and recs:
        # E12: thay improve bằng ruin & recreate đuôi trong thời gian còn lại
        ub = int(inp["L"] * inp["W"] // pk.set_area)
        recs2, tries, acc = ruin_recreate(pk, recs, deadline, rng, ub)
        full2 = {}
        for (s_, o_, x_, y_, _, _) in recs2:
            full2.setdefault(s_, []).append((o_, x_, y_))
        t_acc = None if pk.rr_t_acc is None else round(pk.rr_t_acc - t_start, 1)
        cfg = dict(cfg, n_greedy=n, rr_tries=tries, rr_acc=acc, t_rr_acc=t_acc, t_greedy_end=None, **diag)
        return (len(full2), -used_length(full2, None), pk.to_output_mm(full2), cfg)
    cfg = dict(cfg, n_greedy=n, t_greedy_end=round(time.time() - t_start, 2), **diag)  # E03a: đo đóng góp của improve
    try:
        if cfg.get("inc"):
            lay = improve_layout(pk, Layout.from_mm(pk, full), deadline, rng)
        else:
            lay = improve(pk, full, deadline, rng)
        if lay.n_sets() >= n:
            return (lay.n_sets(), -lay.used_length(), lay.to_output(), cfg)
    except Exception as e:  # nén lỗi thì vẫn giữ lời giải lưới
        print("improve lỗi:", e, file=sys.stderr)
    return (n, negl, _out(pk, full, cfg), cfg)


def _out(pk, full, cfg):
    return pk.to_output_mm(full) if cfg.get("inc") else pk.to_output(full)


def _proc_main(wargs, q):
    """Thân tiến trình con: gửi checkpoint + kết quả cuối qua hàng đợi; lỗi không làm mất checkpoint đã gửi."""
    wid = wargs[1]
    fault = os.environ.get("NEST_FAULT", "")  # chỉ dùng cho test: "crash:<wid>" hoặc "hang:<wid>"

    def report(kind, r):
        q.put((kind, wid, r))
        if fault == f"hang:{wid}":
            time.sleep(10 ** 6)

    try:
        if fault == f"crash:{wid}":
            raise RuntimeError("fault injection")
        res = worker(wargs, report=report)
        q.put(("final", wid, res))
    except BaseException as e:  # gồm MemoryError
        try:
            q.put(("error", wid, f"{type(e).__name__}: {e}"))
        except BaseException:
            pass


def select_valid(inp, results, verbose=False):
    """Chọn ứng viên tốt nhất (n, -length) ĐÃ qua validator độc lập. Không ứng viên nào hợp lệ thì thử gỡ
    các bộ vi phạm rồi kiểm lại toàn bộ; cuối cùng trả bố cục rỗng (hợp lệ, n = 0)."""
    from validator import check as vcheck
    results = sorted((r for r in results if r is not None), key=lambda r: (r[0], r[1]), reverse=True)
    for r in results:
        rep = vcheck(inp, r[2])
        if rep["valid"]:
            return r[2], rep
        print(f"[validator] loại ứng viên n={r[0]}: {rep['errors'][:2]}", file=sys.stderr)
    if results:
        out = results[0][2]
        rep = vcheck(inp, out)
        bad = set(rep["bad_sets"])
        keep = [p for p in out["placements"] if str(p.get("set_id")) not in bad]
        ids = {s: k + 1 for k, s in enumerate(sorted({p["set_id"] for p in keep}))}
        out2 = {"placements": [dict(p, set_id=ids[p["set_id"]]) for p in keep]}
        rep2 = vcheck(inp, out2)
        if rep2["valid"]:
            return out2, rep2
    out = {"placements": []}
    return out, vcheck(inp, out)


def _solve_sparrow(inp, hard, verbose, workers=None):
    """E15–E18: engine sparrow; None nếu thiếu spyrrow / lỗi / không ra lời giải (khi đó solve() chạy đường cũ với thời gian còn lại)."""
    try:
        import sparrow_engine
        log = {}
        sp_workers = int(CFG_OVERRIDE.get("sp_workers", workers if workers is not None else (os.cpu_count() or 4)))
        opts = {}
        for k_cfg, k_opt in (
            ("sp_wall_reclaim", "wall_reclaim"),
            ("sp_conc", "conc"),
            ("sp_poly_simpl", "poly_simpl"),
            ("sp_expl_frac", "expl_frac"),
            ("sp_iter_lim", "iter_no_imprv_limit"),
            ("sp_strike_lim", "strike_limit"),
            ("sp_ws_free", "ws_free"),
            ("sp_ws_frac", "ws_frac"),
            ("sp_ws_exact", "ws_exact"),
            ("sp_ws_et", "ws_et"),
            ("sp_ws_sep1", "ws_sep1"),
            ("sp_ws_sep2", "ws_sep2"),
            ("sp_ws_e2_frac", "ws_e2_frac"),
        ):
            if k_cfg in CFG_OVERRIDE:
                opts[k_opt] = CFG_OVERRIDE[k_cfg]
        out = sparrow_engine.ladder(
            inp,
            hard - time.time() - 0.5,
            float(CFG_OVERRIDE.get("sp_start", 0.5)),
            sp_workers,
            float(CFG_OVERRIDE.get("sp_sep", 1.02)),
            int(CFG_OVERRIDE.get("sp_seed", 0)),
            log,
            str(CFG_OVERRIDE.get("sp_orient", "mrr4")),
            opts=opts,
        )
        if verbose:
            print("sparrow=" + json.dumps(log), file=sys.stderr)
        return out
    except Exception as e:
        print(f"sparrow lỗi: {type(e).__name__}: {e}", file=sys.stderr)
        return None


def solve(inp, time_limit=100.0, verbose=False, workers=None, t_start=None, reserve=2.0):
    """time_limit là ngân sách end-to-end tính từ t_start (mặc định: lúc gọi solve).
    reserve: giây dành cho kiểm lời giải + ghi file sau khi dừng tìm kiếm."""
    t0 = time.time() if t_start is None else t_start
    hard = t0 + time_limit - reserve  # coordinator dừng cứng tại đây
    deadline = hard - 1.0  # worker dừng mềm sớm hơn để kịp gửi kết quả
    if CFG_OVERRIDE.get("engine") == "sparrow":  # E15
        out = _solve_sparrow(inp, hard, verbose, workers=workers)
        if out is not None:
            return out
        if hard - time.time() < 2.0:  # không đủ thời gian khởi động pool dự phòng -> trả rỗng an toàn đúng hạn
            return {"placements": []}
    if workers is None:
        workers = max(1, min(12, (os.cpu_count() or 2) // 2))
    results, log = [], []
    if workers == 1:
        results = [worker((inp, 0, deadline, -1))]
    else:
        for v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
            os.environ[v] = "1"  # tiến trình con kế thừa biến môi trường này
        ctx = mp.get_context("spawn")
        q = ctx.Queue()
        procs = [ctx.Process(target=_proc_main, args=((inp, w, deadline, 1, dict(CFG_OVERRIDE)), q), daemon=True) for w in range(workers)]
        for p in procs:
            p.start()
        best_by = {}
        finished = set()
        while len(finished) < workers and time.time() < hard:
            try:
                kind, wid, r = q.get(timeout=max(0.01, min(0.5, hard - time.time())))
            except queue.Empty:
                if not any(p.is_alive() for p in procs) and q.empty():
                    break  # mọi worker đã chết mà không gửi final
                continue
            if kind in ("ckpt", "final") and r is not None:
                if wid not in best_by or (r[0], r[1]) > best_by[wid][:2]:
                    best_by[wid] = r
            if kind in ("final", "error"):
                finished.add(wid)
                if kind == "error":
                    log.append(f"worker {wid}: {r}")
        t_loop = time.time()
        for p in procs:
            if p.is_alive():
                p.terminate()
        for p in procs:
            p.join(timeout=max(0.05, hard + 0.5 - time.time()))
        log.append(f"loop_end={t_loop - t0:.2f}s join_end={time.time() - t0:.2f}s")
        results = list(best_by.values())
        if len(finished) < workers:
            log.append(f"{workers - len(finished)} worker không kịp kết thúc, đã dừng cứng")
    out, rep = select_valid(inp, results, verbose)
    log.append(f"select_end={time.time() - t0:.2f}s")
    if verbose:
        ns = sorted((r[0] for r in results if r is not None), reverse=True)
        gi = [(r[3].get("n_greedy"), r[0], r[3].get("t_greedy_end")) for r in results if r is not None]
        dg = [{k: r[3].get(k) for k in ("res", "g_runs", "g_ns", "t_gbest", "rr_tries", "rr_acc", "t_rr_acc")}
              for r in results if r is not None]
        print("diag=" + json.dumps(dg), file=sys.stderr)
        print(f"n={rep['n_strict']} all={ns} greedy->final={gi} t={time.time() - t0:.1f}s {'; '.join(log)}", file=sys.stderr)
    return out


def dump(out, path, inp=None):
    """Ghi JSON (làm tròn 9 chữ số, cấm NaN/Inf), ghi tạm rồi os.replace. Nếu có inp: đọc lại file tạm,
    kiểm bằng validator; bản làm tròn lỗi thì ghi bản đủ chính xác; vẫn lỗi thì ghi bố cục rỗng."""
    def fmt(x):
        return float(f"{x:.9f}")

    def rounded(o):
        ps = []
        for p in o["placements"]:
            q = dict(p)
            if "vertices" in q:
                q["vertices"] = [[fmt(x), fmt(y)] for x, y in q["vertices"]]
            else:
                q["center"] = [fmt(c) for c in q["center"]]
            ps.append(q)
        return {"placements": ps}

    tmp = f"{path}.tmp{os.getpid()}"
    for make in (lambda: rounded(out), lambda: out, lambda: {"placements": []}):
        try:
            cand = make()
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cand, f, allow_nan=False)
        except (ValueError, TypeError, KeyError) as e:  # NaN/Inf hoặc cấu trúc lạ: thử phương án sau
            print(f"[dump] không ghi được: {e}", file=sys.stderr)
            continue
        if inp is None:
            break
        from validator import check as vcheck, load_json_strict
        with open(tmp, encoding="utf-8") as f:
            if vcheck(inp, load_json_strict(f.read()))["valid"]:
                break
        print("[dump] bản ghi không hợp lệ sau serialize, thử phương án dự phòng", file=sys.stderr)
    os.replace(tmp, path)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--time", type=float, default=100.0)
    ap.add_argument("-v", action="store_true")
    ap.add_argument("--workers", type=int, default=None)
    ap.add_argument("--override", default="", help='JSON ép cấu hình, vd {"res": 3.0} (chỉ cho thí nghiệm)')
    a = ap.parse_args()
    if a.override:
        CFG_OVERRIDE.update(json.loads(a.override))
    from validator import load_json_strict
    with open(a.input, encoding="utf-8") as f:
        inp = load_json_strict(f.read())
    try:
        out = solve(inp, a.time, a.v, a.workers, t_start=T_ENTRY)
    except Exception as e:  # lỗi bất ngờ: vẫn ghi lời giải hợp lệ (rỗng) thay vì không có file
        print(f"solve lỗi: {type(e).__name__}: {e}", file=sys.stderr)
        out = {"placements": []}
    dump(out, a.output, inp)
    if a.v:
        print(f"wall={time.time() - T_ENTRY:.2f}s", file=sys.stderr)
