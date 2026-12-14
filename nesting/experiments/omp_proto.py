"""E04-proto: chèn thêm bộ có chồng lấn rồi khử chồng lấn bằng GLS trên raster (kế thừa R3, Umetani & Murakami 2022).

Kế thừa R3: hàm phạt chồng lấn có trọng số theo cặp alpha_ij (khởi 1.0), cập nhật (14)
alpha_ij += f_ij / max f khi kẹt cực tiểu địa phương; fast local search (chỉ mảnh đang chồng lấn mới được xét,
kích hoạt hàng xóm khi có thay đổi); dừng khi tổng chồng lấn = 0.
Lệch có chủ đích (ghi vào decision log): f_ij = số ô raster chồng lấn (thay độ xuyên); lân cận = cửa sổ 2D bán kính R
quét bằng FFT trên mọi góc xoay của mảnh (thay line search ngang/dọc luân phiên).
Raster dùng đúng mặt nạ bảo thủ của solver => tổng chồng lấn = 0 ⇒ khoảng cách >= GAP (cùng lập luận P0).

Dùng: python omp_proto.py <nesting_dir> <input.json> <budget_s> <mode: omp|improve> [R]
"""
import json
import math
import sys
import time

import numpy as np

sys.path.insert(0, sys.argv[1])
import solver  # noqa: E402
from scipy.fft import next_fast_len, rfft, irfft, rfft2, irfft2  # noqa: E402

solver.FFT_WORKERS = 1


class OMP:
    def __init__(self, pk, full, rng, R=40):
        self.pk, self.rng, self.R = pk, rng, R
        self.G = np.zeros((pk.gy, pk.gx), np.float32)
        self.pcs = []  # [ti, ori, cx, cy, sid]
        self._B = None
        self.ti_of = {id(t): i for i, t in enumerate(pk.types)}
        for s in sorted(full):
            for (ori, cx, cy) in full[s]:
                self._add(len(self.pcs), [self.ti_of[id(ori.ptype)], ori, cx, cy, s], new=True)
        self.alpha = {}
        self.spec = {}
        self.line = False
        self.trace = []
        self.t_ref = time.time()

    # --- lưới ---
    def _box(self, p):
        ori, cx, cy = p[1], p[2], p[3]
        gx0, gy0 = cx - ori.pad + self.pk.P, cy - ori.pad + self.pk.P
        return gx0, gy0, gx0 + ori.mw, gy0 + ori.mh

    def _stamp(self, p, sign):
        gx0, gy0, gx1, gy1 = self._box(p)
        self.G[gy0:gy1, gx0:gx1] += sign * p[1].mask

    def _add(self, k, p, new=False):
        if new:
            self.pcs.append(p)
        else:
            self.pcs[k] = p
        self._stamp(p, +1)
        self._B = None

    def boxes(self):
        if self._B is None or len(self._B) != len(self.pcs):
            self._B = np.array([self._box(p) for p in self.pcs], dtype=np.int64).reshape(-1, 4)
        return self._B

    def overlap_of(self, k):
        p = self.pcs[k]
        gx0, gy0, gx1, gy1 = self._box(p)
        m = p[1].mask
        return float(((self.G[gy0:gy1, gx0:gx1] - m) * m).sum())

    def pair_overlap(self, i, j):
        bi, bj = self._box(self.pcs[i]), self._box(self.pcs[j])
        x0, y0, x1, y1 = max(bi[0], bj[0]), max(bi[1], bj[1]), min(bi[2], bj[2]), min(bi[3], bj[3])
        if x0 >= x1 or y0 >= y1:
            return 0.0
        mi = self.pcs[i][1].mask[y0 - bi[1]:y1 - bi[1], x0 - bi[0]:x1 - bi[0]]
        mj = self.pcs[j][1].mask[y0 - bj[1]:y1 - bj[1], x0 - bj[0]:x1 - bj[0]]
        return float((mi * mj).sum())

    def neighbors(self, k, B=None, region=None):
        B = self.boxes() if B is None else B
        x0, y0, x1, y1 = region if region is not None else B[k]
        hit = (B[:, 0] < x1) & (B[:, 2] > x0) & (B[:, 1] < y1) & (B[:, 3] > y0)
        hit[k] = False
        return np.nonzero(hit)[0]

    def a(self, i, j):
        return self.alpha.get((min(i, j), max(i, j)), 1.0)

    # --- tìm vị trí tốt nhất cho mảnh k trong cửa sổ (hoặc cả tấm) với lưới phạt H ---
    def best_pos(self, k, weighted=True, full_sheet=False):
        pk, P = self.pk, self.pk.P
        p = self.pcs[k]
        t = pk.types[p[0]]
        R = self.R
        if full_sheet:
            c0, r0, c1, r1 = 0, 0, pk.gx, pk.gy
        else:
            c0 = max(0, p[2] - R - pk.maxpad + P - 1)
            r0 = max(0, p[3] - R - pk.maxpad + P - 1)
            c1 = min(pk.gx, p[2] + R + P + pk.maxmw + 1)
            r1 = min(pk.gy, p[3] + R + P + pk.maxmh + 1)
        self._stamp(p, -1)  # bỏ mảnh k khỏi lưới
        if weighted and not full_sheet:
            H = np.zeros((r1 - r0, c1 - c0), np.float32)
            B = self.boxes()
            for j in self.neighbors(k, B, (c0, r0, c1, r1)):
                bj = B[j]
                x0, y0, x1, y1 = max(bj[0], c0), max(bj[1], r0), min(bj[2], c1), min(bj[3], r1)
                H[y0 - r0:y1 - r0, x0 - c0:x1 - c0] += self.a(k, j) * self.pcs[j][1].mask[y0 - bj[1]:y1 - bj[1], x0 - bj[0]:x1 - bj[0]]
        else:
            H = self.G[r0:r1, c0:c1]
        best = None
        Hh, Hw = H.shape
        S = (next_fast_len(Hh, real=True), next_fast_len(Hw, real=True))
        FH = rfft2(H, s=S)
        for ori in t["oris"]:
            if ori.mh > Hh or ori.mw > Hw:
                continue
            key_ = (id(ori), S)
            sp = self.spec.get(key_)
            if sp is None:
                sp = self.spec[key_] = np.conj(rfft2(ori.mask, s=S))
            V = irfft2(FH * sp, s=S)[:Hh - ori.mh + 1, :Hw - ori.mw + 1]  # V[r, c]: gốc mặt nạ tại (r0+r, c0+c)
            cx = np.arange(V.shape[1]) + c0 + ori.pad - P
            cy = np.arange(V.shape[0]) + r0 + ori.pad - P
            max_cx = int(math.floor((pk.L - ori.w) / pk.res + 1e-9))
            max_cy = int(math.floor((pk.W - ori.h) / pk.res + 1e-9))
            okc = (cx >= 0) & (cx <= max_cx)
            okr = (cy >= 0) & (cy <= max_cy)
            if not full_sheet:
                okc &= np.abs(cx - p[2]) <= R
                okr &= np.abs(cy - p[3]) <= R
            if not okc.any() or not okr.any():
                continue
            ic, ir = np.nonzero(okc)[0], np.nonzero(okr)[0]
            V = V[ir[0]:ir[-1] + 1, ic[0]:ic[-1] + 1]
            cx, cy = cx[ic[0]:ic[-1] + 1], cy[ir[0]:ir[-1] + 1]
            vmin = max(float(V.min()), 0.0)
            if best is not None and vmin > best[0] + 1e-3:
                continue
            rr, cc = np.nonzero(V <= vmin + 1e-3)
            key = (cx[cc] * pk.res + ori.w) * 1e4 + cy[rr]
            i = int(np.argmin(key))
            cand = (round(vmin, 3), float(key[i]), ori, int(cx[cc[i]]), int(cy[rr[i]]))
            if best is None or cand[:2] < best[:2]:
                best = cand
        self._stamp(p, +1)  # trả lại
        return best

    # --- R3 Alg.2: line search ngang/dọc trên toàn chiều (mảnh k đã được gỡ khỏi lưới) ---
    def _spec32(self, ori, S):
        key_ = (id(ori), S, 32)
        sp = self.spec.get(key_)
        if sp is None:
            sp = self.spec[key_] = np.conj(rfft2(ori.mask.astype(np.float32), s=S))
        return sp

    def line_search(self, k, ori, cx, cy, axis):
        pk, P = self.pk, self.pk.P
        max_cx = int(math.floor((pk.L - ori.w) / pk.res + 1e-9))
        max_cy = int(math.floor((pk.W - ori.h) / pk.res + 1e-9))
        if max_cx < 0 or max_cy < 0:
            return None
        gx0, gy0 = cx - ori.pad + P, cy - ori.pad + P
        if axis == 0:
            c0, r0, c1, r1 = 0, gy0, pk.gx, gy0 + ori.mh
        else:
            c0, r0, c1, r1 = gx0, 0, gx0 + ori.mw, pk.gy
        H = np.zeros((r1 - r0, c1 - c0), np.float32)
        B = self.boxes()
        for j in self.neighbors(k, B, (c0, r0, c1, r1)):
            bj = B[j]
            x0, y0, x1, y1 = max(bj[0], c0), max(bj[1], r0), min(bj[2], c1), min(bj[3], r1)
            H[y0 - r0:y1 - r0, x0 - c0:x1 - c0] += self.a(k, j) * self.pcs[j][1].mask[y0 - bj[1]:y1 - bj[1], x0 - bj[0]:x1 - bj[0]]
        # chỉ cần tương quan tại độ lệch 0 theo trục ngắn => FFT 1D theo trục dài rồi cộng phổ các hàng/cột
        if axis == 0:
            n = next_fast_len(H.shape[1], real=True)
            key_ = (id(ori), n, "h")
            sp = self.spec.get(key_)
            if sp is None:
                sp = self.spec[key_] = np.conj(rfft(ori.mask.astype(np.float32), n=n, axis=1))
            v = irfft((rfft(H, n=n, axis=1) * sp).sum(axis=0), n=n)[:H.shape[1] - ori.mw + 1]
            pos = np.arange(v.size) + ori.pad - P  # cx
            lo, hi = 0, max_cx
        else:
            n = next_fast_len(H.shape[0], real=True)
            key_ = (id(ori), n, "v")
            sp = self.spec.get(key_)
            if sp is None:
                sp = self.spec[key_] = np.conj(rfft(ori.mask.astype(np.float32), n=n, axis=0))
            v = irfft((rfft(H, n=n, axis=0) * sp).sum(axis=1), n=n)[:H.shape[0] - ori.mh + 1]
            pos = np.arange(v.size) + ori.pad - P  # cy
            lo, hi = 0, max_cy
        ok = (pos >= lo) & (pos <= hi)
        v, pos = np.maximum(v[ok], 0.0), pos[ok]
        cur = int(np.nonzero(pos == (cx if axis == 0 else cy))[0][0])
        zero = np.nonzero(v < 0.5e-3)[0]
        i = int(zero[0]) if zero.size else int(np.argmin(v))  # R3: có vị trí không chồng thì lấy trái/thấp nhất
        t = int(pos[i])
        return float(v[i]), float(v[cur]), (t, cy) if axis == 0 else (cx, t)

    def neighbor_search(self, k, ori, cx, cy):
        r = self.line_search(k, ori, cx, cy, 0)
        if r is None:
            return None
        pen, pen0, (nx, ny) = r
        if pen < pen0 - 1e-6:
            cx, cy, pen0 = nx, ny, pen
        axis = 1
        while True:
            pen, _, (nx, ny) = self.line_search(k, ori, cx, cy, axis)
            if pen < pen0 - 1e-6:
                cx, cy, pen0 = nx, ny, pen
                axis = 1 - axis
            else:
                break
        return pen0, cx, cy

    def cdh_move(self, k, cur):
        """R3 Alg.3 dòng 4-16 cho một mảnh: thử mọi góc (thứ tự ngẫu nhiên), nhận nếu phạt có trọng số giảm."""
        pk = self.pk
        p = self.pcs[k]
        t = pk.types[p[0]]
        self._stamp(p, -1)
        moved = False
        for oi in self.rng.permutation(len(t["oris"])):
            ori = t["oris"][oi]
            # giữ tâm bbox khi đổi góc
            cx = int(round(p[2] + (p[1].w - ori.w) / (2 * pk.res)))
            cy = int(round(p[3] + (p[1].h - ori.h) / (2 * pk.res)))
            cx = min(max(cx, 0), int(math.floor((pk.L - ori.w) / pk.res + 1e-9)))
            cy = min(max(cy, 0), int(math.floor((pk.W - ori.h) / pk.res + 1e-9)))
            r = self.neighbor_search(k, ori, cx, cy)
            if r is not None and r[0] < cur - 1e-6:
                cur = r[0]
                p[1], p[2], p[3] = ori, r[1], r[2]
                self._B[k] = self._box(p)
                moved = True
        self._stamp(p, +1)
        return moved

    def weighted_pen(self, k):
        B = self.boxes()
        return sum(self.a(k, j) * self.pair_overlap(k, j) for j in self.neighbors(k, B))

    def move(self, k, ori, cx, cy):
        p = self.pcs[k]
        self._stamp(p, -1)
        p[1], p[2], p[3] = ori, cx, cy
        self._stamp(p, +1)
        if self._B is not None and len(self._B) == len(self.pcs):
            self._B[k] = self._box(p)

    def total_overlap(self):
        return float(sum(self.overlap_of(k) for k in range(len(self.pcs)))) / 2

    def overlapping(self):
        return [k for k in range(len(self.pcs)) if self.overlap_of(k) > 0.5]

    # --- chèn bộ mới ---
    def insert_set(self, sid, per_piece_deadline=None):
        """Chèn bộ sid. per_piece_deadline=None: chèn cả bộ rồi GLS một lần; ngược lại chèn từng mảnh và GLS
        ngay sau mỗi mảnh (trả False nếu một mảnh không khử được chồng lấn trước hạn)."""
        pk = self.pk
        order = sorted(range(len(pk.types)), key=lambda ti: -pk.types[ti]["area"])
        for ti in order:
            for _ in range(pk.types[ti]["qty"]):
                t = pk.types[ti]
                k = len(self.pcs)
                ori = t["oris"][0]
                p = [ti, ori, 0, 0, sid]
                self.pcs.append(p)
                self._stamp(p, +1)
                self._B = None
                b = self.best_pos(k, weighted=False, full_sheet=True)
                self.move(k, b[2], b[3], b[4])
                if per_piece_deadline is not None and not self.gls(per_piece_deadline):
                    return False
        return True

    # --- GLS (R3 Alg.3-4, rút gọn) ---
    def gls(self, deadline):
        it = 0
        while time.time() < deadline:
            A = set(self.overlapping())
            if not A:
                return True
            # CDH với fast local search
            while A and time.time() < deadline:
                k = self.rng.choice(sorted(A))
                A.discard(k)
                cur = self.weighted_pen(k)
                if cur <= 0:
                    continue
                B0 = self.boxes()
                before = set(self.neighbors(k, B0))
                if self.line:
                    moved = self.cdh_move(k, cur)
                else:
                    b = self.best_pos(k, weighted=True)
                    moved = b is not None and b[0] < cur - 1e-6
                    if moved:
                        self.move(k, b[2], b[3], b[4])
                if moved:
                    after = set(self.neighbors(k))
                    for j in before | after:
                        if self.overlap_of(j) > 0.5:
                            A.add(j)
                    if self.overlap_of(k) > 0.5:
                        A.add(k)
                it += 1
            if not self.overlapping():
                return True
            self.trace.append((round(time.time() - self.t_ref, 1), it, len(self.overlapping()), round(self.total_overlap())))
            # cập nhật trọng số (14)
            f = {}
            B = self.boxes()
            for k in self.overlapping():
                for j in self.neighbors(k, B):
                    if j > k:
                        v = self.pair_overlap(k, j)
                        if v > 0:
                            f[(k, j)] = v
            if f:
                m = max(f.values())
                for key, v in f.items():
                    self.alpha[key] = self.alpha.get(key, 1.0) + v / m
        return False

    def snapshot(self):
        return [list(p) for p in self.pcs], self.G.copy(), dict(self.alpha)

    def restore(self, s):
        self.pcs, self.G, self.alpha = [list(p) for p in s[0]], s[1].copy(), dict(s[2])
        self._B = None

    def to_full(self):
        full = {}
        for p in self.pcs:
            full.setdefault(p[4], []).append((p[1], p[2], p[3]))
        return full


def main():
    inp_path, budget, mode = sys.argv[2], float(sys.argv[3]), sys.argv[4]
    R = int(sys.argv[5]) if len(sys.argv) > 5 else 40
    inp = json.load(open(inp_path))
    from validator import check, upper_bound, validate_input
    t0 = time.time()
    end = t0 + budget
    rng = np.random.default_rng(0)
    pk = solver.Packer(inp, 4.0, 0, 800)
    pk.beta = 1.0
    U = upper_bound(validate_input(inp))
    full = pk.run(U, "area", end, rng, 1)
    n0, tg = len(full), time.time() - t0
    log = []
    if mode == "improve":
        from compact import improve
        lay = improve(pk, full, end, rng)
        out = lay.to_output()
    else:
        om = OMP(pk, full, rng, R)
        om.line = mode.startswith('omp1d')
        good = om.snapshot()
        sid = max(full) + 1 if full else 0
        while time.time() < end:
            ts = time.time()
            if mode.endswith('p'):
                ok = om.insert_set(sid, per_piece_deadline=end)
            else:
                om.insert_set(sid)
                ok = om.gls(end)
            log.append((sid, ok, round(time.time() - ts, 1), round(om.total_overlap(), 1)))
            if not ok:
                om.restore(good)
                break
            good = om.snapshot()
            sid += 1
        om.restore(good)
        out = pk.to_output(om.to_full())
    r = check(inp, out)
    print(json.dumps(dict(file=inp_path.split('/')[-1], mode=mode, R=R, n_greedy=n0, t_greedy=round(tg, 1),
                          n=r["n_strict"], valid=r["valid"], U=U, wall=round(time.time() - t0, 1), log=log, trace=(om.trace[:40] if mode != 'improve' else None))), flush=True)


if __name__ == "__main__":
    main()
