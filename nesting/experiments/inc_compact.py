"""E07-proto: greedy raster + nén chính xác từng mảnh ngay khi đặt (incremental compaction).

Căn cứ: R3 Alg.5 (Construct: đặt rồi Compact = trượt trái/xuống luân phiên tới khi không trượt được); A04/E04: raster res 4
làm phình mảnh 9–14% trong pha tìm kiếm, trong khi nén vector đưa khe về ~1,02 mm. Ý tưởng: nén ngay từng mảnh và đóng dấu lại
lưới bằng hình **chính xác** đã trượt (như `Layout.raster`), để các mảnh sau thấy chỗ trống thật thay vì khe ~6,7 mm.

An toàn: mặt nạ lưới của mảnh đã đặt = ô có tâm cách hình thật <= g/2 + SAFETY + h√2/2 (cùng lập luận P0, như Layout.raster);
trượt kiểm bằng khoảng cách chính xác >= g + SAFETY. Validator kiểm lại kết quả.

Dùng: python inc_compact.py <nesting_dir> <input.json> <budget_s> <mode: inc|improve|incimp>
  improve = greedy raster cấu hình 0 + improve (hiện hành)
  inc     = greedy có nén từng mảnh (không improve)
  incimp  = greedy có nén từng mảnh + improve trong thời gian còn lại
"""
import json
import math
import sys
import time

import numpy as np
import shapely
from shapely import contains_xy
from shapely.geometry import Polygon

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else ".")
import solver  # noqa: E402
from solver import GAP, SAFETY, Packer, safe_quad_segs  # noqa: E402

solver.FFT_WORKERS = 1
MIN_D = GAP + SAFETY


class IncPacker(Packer):
    """Packer.run như cũ nhưng mỗi mảnh được trượt chính xác rồi đóng dấu lại bằng hình thật."""

    def _cover(self, g):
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

    def _slide(self, ori, ox, oy, axis, geoms, boxes):
        g = Polygon(ori.local + np.array([ox, oy]))
        x0, y0, x1, y1 = g.bounds
        M = 600.0
        lo = (x0 - M - 2, y0 - 2, x1 + 2, y1 + 2) if axis == 0 else (x0 - 2, y0 - M - 2, x1 + 2, y1 + 2)
        if boxes:
            B = np.asarray(boxes)
            m = (B[:, 0] <= lo[2]) & (B[:, 2] >= lo[0]) & (B[:, 1] <= lo[3]) & (B[:, 3] >= lo[1])
            cand = np.asarray(geoms, dtype=object)[m]
        else:
            cand = np.empty(0, dtype=object)
        total, step = 0.0, 1.0
        limit = min(M, ox if axis == 0 else oy)
        best = None
        while step > 0.01 and total < limit:
            d = min(total + step, limit)
            nx, ny = (ox - d, oy) if axis == 0 else (ox, oy - d)
            gg = Polygon(ori.local + np.array([nx, ny]))
            if len(cand) == 0 or bool(np.all(shapely.distance(gg, cand) >= MIN_D)):
                total, best = d, (nx, ny, gg)
                step = min(step * 2, 8.0)
            else:
                step /= 2
        if best is None:
            return ox, oy, g
        return best

    def run_inc(self, n_target, order="area", deadline=None, rng=None, init=None):
        """init: recs giữ cố định (đóng dấu trước), dùng cho ruin & recreate (E11); bộ mới đánh số tiếp theo."""
        res, P = self.res, self.P
        self.deadline, self.hit_deadline = deadline, False
        grid = np.zeros((self.gy, self.gx), np.float32)
        keys = {ti: self.types[ti]["area"] * (rng.uniform(0.6, 1.4) if order == "random" else 1.0) for ti in range(len(self.types))}
        need = sum(t["qty"] for t in self.types)
        geoms, boxes, recs = [], [], []  # recs: (s, ori, ox, oy, stamp)
        frontier = P
        s_start = 0
        for r in (init or []):
            r0, r1, c0, c1, cov = r[4]
            grid[r0:r1, c0:c1] += cov
            g = Polygon(r[1].local + np.array([r[2], r[3]]))
            geoms.append(g)
            boxes.append(g.bounds)
            recs.append(r)
            frontier = max(frontier, c1)
            s_start = max(s_start, r[0] + 1)
        for s in range(s_start, n_target):
            its = sorted([ti for ti, t in enumerate(self.types) for _ in range(t["qty"])], key=lambda ti: -keys[ti])
            placed_here = 0
            for ti in its:
                if deadline and time.time() > deadline:
                    self.hit_deadline = True
                    break
                t = self.types[ti]
                best = self.find(grid, t, frontier, full=False)
                if best is None and not self.hit_deadline:
                    best = self.find(grid, t, frontier, full=True)
                if self.hit_deadline or best is None:
                    break
                _, ori, cx, cy = best
                ox, oy = cx * res, cy * res
                g = None
                for axis in (0, 1, 0):  # R3 Compact: trái / xuống luân phiên
                    ox, oy, g = self._slide(ori, ox, oy, axis, geoms, boxes)
                stamp = self._cover(g)
                r0, r1, c0, c1, cov = stamp
                grid[r0:r1, c0:c1] += cov
                geoms.append(g)
                boxes.append(g.bounds)
                recs.append((s, ori, ox, oy, stamp))
                frontier = max(frontier, c1)
                placed_here += 1
            if placed_here < need:
                # bỏ bộ dở và dừng (tấm đầy hoặc hết giờ)
                keep = [k for k, r in enumerate(recs) if r[0] != s]
                for r in recs:
                    if r[0] == s:
                        r0, r1, c0, c1, cov = r[4]
                        grid[r0:r1, c0:c1] -= cov
                geoms = [geoms[k] for k in keep]
                boxes = [boxes[k] for k in keep]
                recs = [recs[k] for k in keep]
                break
        return recs

    def recs_to_layout(self, recs):
        from compact import Layout
        lay = Layout(self)
        for (s, ori, ox, oy, _) in recs:
            lay.sets.append(s)
            lay.oris.append(ori)
            lay.pos.append([ox, oy])
            lay.rad.append(0.0)
            lay.geoms.append(Polygon(ori.local + np.array([ox, oy])))
        return lay


def run_inc_tight(pc, pt, n_target, deadline, rng):
    """E10: tìm ứng viên trên lưới SÁT (pt, đệm g/2+SAFETY, không bảo thủ) → kiểm khoảng cách chính xác; vi phạm thì tìm lại
    trên lưới bảo thủ (pc). Sau đó trượt chính xác + đóng dấu cả hai lưới bằng hình thật. Trả (recs, stats)."""
    import shapely as shp
    res = pc.res
    pc.deadline = pt.deadline = deadline
    pc.hit_deadline = pt.hit_deadline = False
    gc = np.zeros((pc.gy, pc.gx), np.float32)
    gt = np.zeros((pt.gy, pt.gx), np.float32)
    keys = {ti: pc.types[ti]["area"] for ti in range(len(pc.types))}
    need = sum(t["qty"] for t in pc.types)
    geoms, boxes, recs = [], [], []
    fc, ft = pc.P, pt.P
    st = {"tight_ok": 0, "tight_bad": 0, "tight_none": 0}

    def exact_ok(ori, ox, oy):
        g = Polygon(ori.local + np.array([ox, oy]))
        if not boxes:
            return True
        B = np.asarray(boxes)
        x0, y0, x1, y1 = g.bounds
        m = (B[:, 0] <= x1 + 2) & (B[:, 2] >= x0 - 2) & (B[:, 1] <= y1 + 2) & (B[:, 3] >= y0 - 2)
        if not m.any():
            return True
        return bool(np.all(shp.distance(g, np.asarray(geoms, dtype=object)[m]) >= MIN_D))

    for s in range(n_target):
        its = sorted([ti for ti, t in enumerate(pc.types) for _ in range(t["qty"])], key=lambda ti: -keys[ti])
        placed_here = 0
        for ti in its:
            if time.time() > deadline:
                pc.hit_deadline = True
                break
            ori = None
            bt = pt.find(gt, pt.types[ti], ft, full=False)
            if bt is None and not pt.hit_deadline:
                bt = pt.find(gt, pt.types[ti], ft, full=True)
            if bt is not None:
                _, ot, cx, cy = bt
                oc = pc.types[ti]["oris"][pt.types[ti]["oris"].index(ot)]
                if exact_ok(oc, cx * res, cy * res):
                    ori, ox, oy = oc, cx * res, cy * res
                    st["tight_ok"] += 1
                else:
                    st["tight_bad"] += 1
            else:
                st["tight_none"] += 1
            if ori is None:
                bc = pc.find(gc, pc.types[ti], fc, full=False)
                if bc is None and not pc.hit_deadline:
                    bc = pc.find(gc, pc.types[ti], fc, full=True)
                if pc.hit_deadline or pt.hit_deadline or bc is None:
                    break
                _, ori, cx, cy = bc
                ox, oy = cx * res, cy * res
            g = None
            for axis in (0, 1, 0):
                ox, oy, g = pc._slide_exact(ori, ox, oy, axis, geoms, boxes)
            sc, stt = pc._cover_exact(g), pt._cover_exact(g)
            gc[sc[0]:sc[1], sc[2]:sc[3]] += sc[4]
            gt[stt[0]:stt[1], stt[2]:stt[3]] += stt[4]
            geoms.append(g)
            boxes.append(g.bounds)
            recs.append((s, ori, ox, oy, (sc, stt)))
            fc, ft = max(fc, sc[3]), max(ft, stt[3])
            placed_here += 1
        if placed_here < need:
            break
    keep = [r for r in recs if r[0] != s] if placed_here < need else recs
    return keep, st


def ruin_recreate(pk, recs, end, rng, U, log):
    """E11 (R9: ruin & recreate, Schrimpf et al. 2000) áp cho đuôi bố cục: gỡ k bộ cuối (theo x), xếp lại bằng run_inc với
    thứ tự/beta ngẫu nhiên; nhận nếu nhiều bộ hơn, hoặc cùng số bộ mà chiều dài dùng ngắn hơn."""
    def key(rs):
        n = len({r[0] for r in rs})
        L = max((r[2] + r[1].w for r in rs), default=0.0)
        return (n, -L)
    best = recs
    tries = 0
    while time.time() < end:
        sets = sorted({r[0] for r in best}, key=lambda s: max(r[2] + r[1].w for r in best if r[0] == s))
        if not sets:
            break
        k = int(rng.integers(1, min(4, len(sets)) + 1))
        ruined = set(sets[-k:])
        keep = [r for r in best if r[0] not in ruined]
        # đánh số lại bộ giữ: 0..m-1 để run_inc tiếp số
        ids = {s: i for i, s in enumerate(sorted({r[0] for r in keep}))}
        keep = [(ids[r[0]],) + tuple(r[1:]) for r in keep]
        pk.beta = float(rng.uniform(0.4, 1.6))
        new = pk.run_inc(U, "random", end, rng, init=keep)
        tries += 1
        if pk.hit_deadline:
            break
        if key(new) > key(best):
            log.append((round(time.time(), 1), k, key(best)[0], key(new)[0], round(-key(new)[1])))
            best = new
    pk.beta = 1.0
    return best, tries


def improve_from_layout(pk, lay, deadline, rng):
    """Giống compact.improve nhưng bắt đầu từ Layout có sẵn."""
    lay.compact(deadline=deadline)
    next_sid = lay.n_sets()
    while time.time() < deadline:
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
        lay.compact(passes=2, deadline=deadline)
    return lay


def main():
    inp_path, budget, mode = sys.argv[2], float(sys.argv[3]), sys.argv[4]
    from validator import check, upper_bound, validate_input
    t0 = time.time()
    end = t0 + budget
    inp = json.load(open(inp_path))
    U = upper_bound(validate_input(inp))
    rng = np.random.default_rng(0)
    pk = IncPacker(inp, 4.0, 0, 800)
    pk.beta = 1.0
    stats = None
    if mode == "incrr":
        recs = pk.run_inc(U, "area", end, rng)
        n0, tg = len({r[0] for r in recs}), time.time() - t0
        log = []
        recs, tries = ruin_recreate(pk, recs, end, rng, U, log)
        stats = {"tries": tries, "accepted": log[:20]}
        lay = pk.recs_to_layout(recs)
    elif mode == "inctight":
        pt = solver.Packer(inp, 4.0, 0, 800, tight=True)
        pt.beta = 1.0
        recs, stats = run_inc_tight(pk, pt, U, end, rng)
        lay = pk.recs_to_layout(recs)
        n0, tg = lay.n_sets(), time.time() - t0
    elif mode == "improve":
        full = pk.run(U, "area", end, rng, 1)
        n0, tg = len(full), time.time() - t0
        from compact import improve
        lay = improve(pk, full, end, rng)
    else:
        recs = pk.run_inc(U, "area", end, rng)
        lay = pk.recs_to_layout(recs)
        n0, tg = lay.n_sets(), time.time() - t0
        if mode == "incimp":
            lay = improve_from_layout(pk, lay, end, rng)
    out = lay.to_output()
    r = check(inp, out)
    print(json.dumps(dict(file=inp_path.replace("\\", "/").split("/")[-1], mode=mode, n_greedy=n0, t_greedy=round(tg, 1),
                          n=r["n_strict"], valid=r["valid"], errors=r["errors"][:2], U=U,
                          wall=round(time.time() - t0, 1), stats=stats)), flush=True)


if __name__ == "__main__":
    main()
