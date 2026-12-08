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
import argparse
import json
import math
import multiprocessing as mp
import os
import sys
import time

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
            geom = Point(r, r)
            buf = r + GAP / 2 + SAFETY + res * math.sqrt(2) / 2 + 0.01
            shape = geom.buffer(buf, quad_segs=32)
        else:
            th = math.radians(angle_deg)
            c, s = math.cos(th), math.sin(th)
            v = ptype["verts"] @ np.array([[c, s], [-s, c]])
            mn = v.min(axis=0)
            v = v - mn
            self.local = v
            self.w, self.h = v[:, 0].max(), v[:, 1].max()
            buf = GAP / 2 + SAFETY + res * math.sqrt(2) / 2
            shape = Polygon(v).buffer(buf, quad_segs=8)
        # mặt nạ: ô (i, j) có tâm ((i+0.5)res, (j+0.5)res) tính từ gốc mặt nạ = -pad*res
        self.pad = int(math.ceil((GAP / 2 + SAFETY + res) / res)) + 2
        nx = int(math.ceil(self.w / res)) + 2 * self.pad + 1
        ny = int(math.ceil(self.h / res)) + 2 * self.pad + 1
        xs = (np.arange(nx) + 0.5 - self.pad) * res
        ys = (np.arange(ny) + 0.5 - self.pad) * res
        X, Y = np.meshgrid(xs, ys)  # shape (ny, nx)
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
            max_cx = int(math.floor((self.L - ori.w) / res + 1e-9))
            max_cy = int(math.floor((self.W - ori.h) / res + 1e-9))
            if max_cx < 0 or max_cy < 0:
                continue
            ny, nx = self.gy - ori.mh + 1, WW - ori.mw + 1
            conf = irfft2(G * self._spec(ori, "m"), s=self.F, workers=FFT_WORKERS)[:ny, :nx]
            # conf[j, i]: va chạm khi gốc mặt nạ ở hàng j, cột x0+i  =>  cx = x0+i+pad-P
            ok = conf < 0.5
            cols = np.arange(nx) + x0 + ori.pad - P
            rows = np.arange(ny) + ori.pad - P
            ok &= (cols[None, :] >= 0) & (cols[None, :] <= max_cx)
            ok &= (rows[:, None] >= 0) & (rows[:, None] <= max_cy)
            if not ok.any():
                continue
            if beta > 0:
                touch = irfft2(S * self._spec(ori, "r"), s=self.F, workers=FFT_WORKERS)[:ny, :nx]
                # điểm = mép phải (mm) - beta * độ dài tiếp xúc (mm) + chút ưu tiên thấp
                val = (cols[None, :] * res + ori.w) - beta * touch * res + 1e-3 * rows[:, None]
                val = np.where(ok, val, np.inf)
                k = int(np.argmin(val))
                rj, ci = divmod(k, nx)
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
        if grid is None:
            grid = np.zeros((self.gy, self.gx), np.float32)
        items = []
        for s in range(n_target):
            for ti, t in enumerate(self.types):
                for _ in range(t["qty"]):
                    items.append((s, ti))
        # xếp theo nhóm `group` bộ một lần; trong nhóm, mảnh lớn trước
        if order == "random":
            keys = {ti: self.types[ti]["area"] * rng.uniform(0.6, 1.4) for ti in range(len(self.types))}
        elif order == "bylen":
            keys = {ti: max(self.types[ti]["oris"][0].w, self.types[ti]["oris"][0].h) for ti in range(len(self.types))}
        else:
            keys = {ti: self.types[ti]["area"] for ti in range(len(self.types))}
        items.sort(key=lambda it: (it[0] // group, -keys[it[1]]))

        dropped = set()
        placed = {}  # s -> list of (ori, cx, cy)
        frontier = P if frontier0 is None else frontier0  # cột phải nhất đã dùng (ô lưới)
        for (s, ti) in items:
            if s in dropped:
                continue
            if deadline and time.time() > deadline:
                return None
            t = self.types[ti]
            best = self.find(grid, t, frontier, full=False)
            if best is None:
                # cuối tấm: quét toàn bộ để lấp lỗ trống phía sau
                best = self.find(grid, t, frontier, full=True)
            if best is None:
                # bỏ cả bộ s
                dropped.add(s)
                for (ori, cx, cy) in placed.pop(s, []):
                    gx0, gy0 = cx - ori.pad + P, cy - ori.pad + P
                    grid[gy0:gy0 + ori.mh, gx0:gx0 + ori.mw] -= ori.mask
                # tấm đã đầy: không mở thêm nhóm bộ mới (tránh quét vô ích)
                last = (s // group + 1) * group
                dropped.update(range(last, n_target))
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

    def to_output(self, full):
        out = []
        for k, s in enumerate(sorted(full)):
            for (ori, cx, cy) in full[s]:
                d = {"set_id": k + 1, "piece_id": ori.ptype["id"]}
                d.update(ori.place(cx * self.res, cy * self.res))
                out.append(d)
        return {"placements": out}


def used_length(full, res):
    return max((cx * res + ori.w for v in full.values() for (ori, cx, cy) in v), default=0.0)


def random_config(rng, k):
    """Lượt 0 là cấu hình tốt nhất đã đo; các lượt sau lấy ngẫu nhiên quanh nó."""
    if k == 0:
        return dict(res=4.0, extra=0, back=800, order="area", group=1, beta=1.0)
    return dict(res=float(rng.choice([4.0, 4.0, 3.0])), extra=0, back=800,
                order="random", group=int(rng.choice([1, 1, 2])), beta=float(rng.uniform(0.4, 1.6)))


def worker(args):
    global FFT_WORKERS
    inp, wid, deadline, fftw = args
    FFT_WORKERS = fftw
    from compact import improve
    rng = np.random.default_rng(1000 + wid)
    t_start = time.time()
    greedy_end = t_start + 0.4 * (deadline - t_start)
    packers = {}
    best = None  # (n, -length, pk, full, cfg)
    k = wid
    while time.time() < greedy_end or best is None:
        if time.time() > deadline and best is not None:
            break
        cfg = random_config(rng, k)
        k += 1000
        key = (cfg["res"], cfg["extra"], cfg["back"])
        if key not in packers:
            packers[key] = Packer(inp, cfg["res"], cfg["extra"], cfg["back"])
        pk = packers[key]
        pk.beta = cfg["beta"]
        ub = int(inp["L"] * inp["W"] // pk.set_area)
        # lượt đầu luôn được chạy xong (thêm tối đa 15 s) để không bao giờ trả về lời giải rỗng
        dl = deadline if best is not None else deadline + 15
        full = pk.run(ub, cfg["order"], dl, rng, cfg["group"])
        if full is None:
            break
        cand = (len(full), -used_length(full, pk.res))
        if best is None or cand > best[:2]:
            best = (cand[0], cand[1], pk, full, cfg)
    if best is None:
        return None
    n, negl, pk, full, cfg = best
    try:
        lay = improve(pk, full, deadline, rng)
        if lay.n_sets() >= n:
            return (lay.n_sets(), -lay.used_length(), lay.to_output(), cfg)
    except Exception as e:  # nén lỗi thì vẫn giữ lời giải lưới
        print("improve lỗi:", e, file=sys.stderr)
    return (n, negl, pk.to_output(full), cfg)


def solve(inp, time_limit=100.0, verbose=False, workers=None):
    t0 = time.time()
    deadline = t0 + time_limit
    if workers is None:
        workers = max(1, min(12, (os.cpu_count() or 2) // 2))
    if workers == 1:
        results = [worker((inp, 0, deadline, -1))]
    else:
        for v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
            os.environ[v] = "1"  # tiến trình con kế thừa biến môi trường này
        ctx = mp.get_context("spawn")
        with ctx.Pool(workers) as pool:
            results = pool.map(worker, [(inp, w, deadline, 1) for w in range(workers)])
    results = [r for r in results if r is not None]
    if not results:
        return {"placements": []}
    best = max(results, key=lambda r: (r[0], r[1]))
    if verbose:
        print(f"n={best[0]} length={-best[1]:.1f}mm cfg={best[3]} "
              f"all={sorted((r[0] for r in results), reverse=True)} t={time.time() - t0:.1f}s", file=sys.stderr)
    return best[2]


def dump(out, path):
    def fmt(x):
        return float(f"{x:.9f}")
    for p in out["placements"]:
        if "vertices" in p:
            p["vertices"] = [[fmt(x), fmt(y)] for x, y in p["vertices"]]
        else:
            p["center"] = [fmt(c) for c in p["center"]]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--time", type=float, default=100.0)
    ap.add_argument("-v", action="store_true")
    ap.add_argument("--workers", type=int, default=None)
    a = ap.parse_args()
    inp = json.load(open(a.input, encoding="utf-8"))
    out = solve(inp, a.time, a.v, a.workers)
    dump(out, a.output)
