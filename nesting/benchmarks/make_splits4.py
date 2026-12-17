"""Tạo phân hoạch Trụ cột 4 (`ablation60`: 60, `holdout4`: 150, `finals_reserve`: 138) từ TOÀN BỘ 348 tệp
chưa dùng trong `data/ITHackathon/train` (sau khi trừ hợp cả 7 split lịch sử:
`legacy20 ∪ dev ∪ holdout ∪ dev2 ∪ holdout2 ∪ dev3 ∪ holdout3` = 652 tệp).

Khắc phục triệt để các nhược điểm của `make_splits3.py` theo phản biện P0.2:
  1. Lấy mẫu trên toàn bộ 348 tệp (không bỏ 94 tệp có fingerprint trùng lịch sử để tránh thiên lệch chọn mẫu),
     đồng thời gắn nhãn `novel` / `prior_overlap` cho từng tệp để báo cáo phân tầng riêng.
  2. Gom thành phần liên thông theo fingerprint mảnh trên 348 tệp và phân bổ NGUYÊN THÀNH PHẦN đồng thời
     cho cả 3 tập (`60 / 150 / 138`) bằng tìm kiếm có ràng buộc (seed cố định `20261217`), KHÔNG cắt `[:60]`,
     KHÔNG ưu tiên tham lam `dev` trước, KHÔNG chèn singleton làm lệch phân bố họ mảnh.
  3. Cân bằng đồng thời: số lượng `prior_overlap`, trung bình số mảnh/bộ và trung bình cận trên `U`.
  4. Khẳng định cứng: đúng kích thước `60 / 150 / 138`, hợp = đúng 348 tệp, giao với 652 tệp cũ = rỗng,
     và 0 fingerprint mảnh dùng chung giữa 3 tập mới.

Không sửa đổi bất kỳ split lịch sử nào trong `splits.json`. Ghi thêm metadata thành phần vào
`splits_p4_meta.json` để phục vụ paired component-cluster bootstrap.
"""
from __future__ import annotations

import collections
import hashlib
import json
import random
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

from shapely.geometry import Polygon

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from validator import upper_bound, validate_input  # noqa: E402

DATA = HERE.parent.parent / "data" / "ITHackathon" / "train"
SEED4 = 20261217
TARGETS = {"ablation60": 60, "holdout4": 150, "finals_reserve": 138}
PRIOR_SPLITS = ("legacy20", "dev", "holdout", "dev2", "holdout2", "dev3", "holdout3")


def piece_fingerprints(inp: dict) -> Set[Tuple]:
    fps: Set[Tuple] = set()
    for p in inp["pieces"]:
        if "radius" in p or p.get("circle"):
            fps.add(("C", round(float(p["radius"]), 1)))
        else:
            poly = Polygon(p["vertices"])
            fps.add(("P", len(p["vertices"]), round(poly.area), round(poly.length)))
    return fps


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def assign_whole_components(comps: List[dict], targets: Dict[str, int], seed: int) -> Dict[str, List[int]]:
    """Phân bổ nguyên thành phần liên thông cho 3 tập (60, 150, 138) bằng DP + tối ưu cân bằng."""
    names = list(targets.keys())
    tot_n = sum(targets.values())
    assert sum(c["size"] for c in comps) == tot_n

    tot_ov = sum(c["n_overlap"] for c in comps)
    tot_p = sum(c["sum_pieces"] for c in comps)
    tot_u = sum(c["sum_U"] for c in comps)
    mean_p_all = tot_p / tot_n
    mean_u_all = tot_u / tot_n

    def loss(bins: Dict[str, List[int]]) -> float:
        sc = 0.0
        for nm in names:
            idxs = bins[nm]
            n = targets[nm]
            ov = sum(comps[i]["n_overlap"] for i in idxs)
            mp = sum(comps[i]["sum_pieces"] for i in idxs) / n
            mu = sum(comps[i]["sum_U"] for i in idxs) / n
            tgt_ov = tot_ov * n / tot_n
            # Cân bằng chặt tỷ lệ prior_overlap, số mảnh/bộ và cận trên U
            sc += ((ov - tgt_ov) / max(1.0, tot_ov * 0.05)) ** 2 * 4.0
            sc += ((mp - mean_p_all) / max(1.0, mean_p_all * 0.05)) ** 2
            sc += ((mu - mean_u_all) / max(1.0, mean_u_all * 0.05)) ** 2
        return sc

    # Tìm nhiều nghiệm phân hoạch chính xác (60, 150, 138) bằng DP ngẫu nhiên thứ tự rồi tối ưu hoán đổi cùng cỡ
    rng = random.Random(seed)
    t0, t1 = targets[names[0]], targets[names[1]]

    def find_exact_partition() -> Dict[str, List[int]]:
        # Đặt các thành phần lớn trước (xáo trộn trong cùng cỡ) + cắt nhánh s2 <= t2 + tách singleton
        t2 = targets[names[2]]
        big = [i for i in range(len(comps)) if comps[i]["size"] > 1]
        ones = [i for i in range(len(comps)) if comps[i]["size"] == 1]
        rng.shuffle(big)
        big.sort(key=lambda i: (-comps[i]["size"], rng.random()))
        rng.shuffle(ones)
        bins: Dict[str, List[int]] = {nm: [] for nm in names}
        rem = [t0, t1, t2]
        # Gán nguyên thành phần size >= 2 trước theo tỷ lệ dung lượng còn lại
        for idx in big:
            sz = comps[idx]["size"]
            cands = [b for b in (0, 1, 2) if rem[b] >= sz]
            if not cands:
                return {}
            b = rng.choices(cands, weights=[rem[x] for x in cands], k=1)[0]
            bins[names[b]].append(idx)
            rem[b] -= sz
        # Lấp đúng số singleton còn thiếu bằng xáo trộn ngẫu nhiên
        if sum(rem) != len(ones):
            return {}
        pos = 0
        for b in (0, 1, 2):
            bins[names[b]].extend(ones[pos : pos + rem[b]])
            pos += rem[b]
        return bins

    # Chạy 200 lần khởi tạo ngẫu nhiên nguyên thành phần + 1500 bước hoán đổi cùng cỡ (tối ưu cân bằng overlap/pieces/U)
    best_bins = None
    best_sc = float("inf")
    for _ in range(200):
        bins = find_exact_partition()
        if not bins:
            continue
        cur_sc = loss(bins)
        for _step in range(1500):
            b1, b2 = rng.sample(names, 2)
            l1, l2 = bins[b1], bins[b2]
            if not l1 or not l2:
                continue
            p1 = rng.randrange(len(l1))
            i1 = l1[p1]
            sz1 = comps[i1]["size"]
            cands = [p for p, i in enumerate(l2) if comps[i]["size"] == sz1]
            if not cands:
                continue
            p2 = rng.choice(cands)
            i2 = l2[p2]
            l1[p1], l2[p2] = i2, i1
            nsc = loss(bins)
            if nsc <= cur_sc:
                cur_sc = nsc
            else:
                l1[p1], l2[p2] = i1, i2
        if cur_sc < best_sc:
            best_sc = cur_sc
            best_bins = {nm: sorted(bins[nm]) for nm in names}

    assert best_bins is not None
    return best_bins


def main() -> None:
    sp_path = HERE / "splits.json"
    sp = json.loads(sp_path.read_text(encoding="utf-8"))
    for k in TARGETS:
        if k in sp:
            sys.exit(f"Đã có `{k}` trong splits.json — không tạo lại để bảo vệ tính một lần!")

    used: Set[str] = set()
    for k in PRIOR_SPLITS:
        used.update(sp[k])
    assert len(used) == 652, f"Kỳ vọng 652 tệp lịch sử, thấy {len(used)}"

    used_fps: Set[Tuple] = set()
    for fn in sorted(used):
        inp = json.loads((DATA / fn).read_text(encoding="utf-8"))
        used_fps |= piece_fingerprints(inp)

    pool: Dict[str, dict] = {}
    fp_to_files = collections.defaultdict(list)
    for p in sorted(DATA.glob("set_*.json")):
        if p.name in used:
            continue
        raw = p.read_bytes()
        inp = json.loads(raw.decode("utf-8"))
        s = validate_input(inp, mode="competition_strict")
        fps = piece_fingerprints(inp)
        is_ov = bool(fps & used_fps)
        pool[p.name] = dict(
            name=p.name,
            sha256=sha256_bytes(raw),
            pieces=sum(int(t["qty"]) for t in s["types"].values()),
            n_types=len(s["types"]),
            U=int(upper_bound(s)),
            fps=fps,
            prior_overlap=is_ov,
        )
        for fp in fps:
            fp_to_files[fp].append(p.name)

    assert len(pool) == sum(TARGETS.values()) == 348, f"Kỳ vọng 348 tệp chưa dùng, thấy {len(pool)}"

    # Thành phần liên thông theo fingerprint mảnh trên 348 tệp
    adj = collections.defaultdict(set)
    for fs in fp_to_files.values():
        if len(fs) > 1:
            for a in fs:
                for b in fs:
                    if a != b:
                        adj[a].add(b)

    seen: Set[str] = set()
    comps: List[dict] = []
    for fname in sorted(pool):
        if fname in seen:
            continue
        q = [fname]
        seen.add(fname)
        comp = []
        while q:
            u = q.pop()
            comp.append(u)
            for v in sorted(adj[u]):
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        comp.sort()
        cid = f"c{len(comps):03d}"
        comps.append(dict(
            id=cid,
            files=comp,
            size=len(comp),
            n_overlap=sum(1 for f in comp if pool[f]["prior_overlap"]),
            sum_pieces=sum(pool[f]["pieces"] for f in comp),
            sum_U=sum(pool[f]["U"] for f in comp),
            fps=set().union(*(pool[f]["fps"] for f in comp)),
        ))

    bins = assign_whole_components(comps, TARGETS, SEED4)
    splits_out: Dict[str, List[str]] = {}
    split_fps: Dict[str, Set[Tuple]] = {}
    file_meta: Dict[str, dict] = {}
    for nm, idxs in bins.items():
        fs: List[str] = []
        fps_u: Set[Tuple] = set()
        for i in idxs:
            c = comps[i]
            fs.extend(c["files"])
            fps_u |= c["fps"]
            for fn in c["files"]:
                file_meta[fn] = {
                    "split": nm,
                    "component_id": c["id"],
                    "component_size": c["size"],
                    "prior_overlap": pool[fn]["prior_overlap"],
                    "pieces": pool[fn]["pieces"],
                    "n_types": pool[fn]["n_types"],
                    "U": pool[fn]["U"],
                    "sha256": pool[fn]["sha256"],
                }
        fs.sort()
        assert len(fs) == TARGETS[nm]
        splits_out[nm] = fs
        split_fps[nm] = fps_u

    # Khẳng định rời nhau tuyệt đối theo tệp và theo fingerprint giữa cả 3 tập mới
    names = list(TARGETS.keys())
    all_new = set().union(*(set(splits_out[nm]) for nm in names))
    assert len(all_new) == 348
    assert all_new.isdisjoint(used)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            assert set(splits_out[a]).isdisjoint(splits_out[b])
            inter_fp = split_fps[a] & split_fps[b]
            assert not inter_fp, f"Rò rỉ fingerprint giữa {a} và {b}: {len(inter_fp)}"

    # Cập nhật splits.json (giữ nguyên toàn bộ các khóa cũ)
    for nm, fs in splits_out.items():
        sp[nm] = fs
        sp.setdefault("hashes", {})[nm] = sha256_bytes(json.dumps(fs).encode("utf-8"))[:16]
    sp["seed4"] = SEED4
    sp_path.write_text(json.dumps(sp, indent=1, ensure_ascii=False), encoding="utf-8")

    # Ghi metadata chi tiết cho component-cluster bootstrap
    summary = {}
    for nm in names:
        fs = splits_out[nm]
        cids = sorted({file_meta[f]["component_id"] for f in fs})
        max_c = max(comps[int(c[1:])]["size"] for c in cids)
        n_ov = sum(1 for f in fs if file_meta[f]["prior_overlap"])
        summary[nm] = {
            "count": len(fs),
            "novel": len(fs) - n_ov,
            "prior_overlap": n_ov,
            "n_components": len(cids),
            "largest_component": max_c,
            "mean_pieces": round(sum(file_meta[f]["pieces"] for f in fs) / len(fs), 3),
            "mean_U": round(sum(file_meta[f]["U"] for f in fs) / len(fs), 3),
            "list_sha256": sha256_bytes(json.dumps(fs).encode("utf-8")),
        }

    meta = {
        "seed4": SEED4,
        "total_pool": len(pool),
        "total_components": len(comps),
        "note": "Fingerprint equality is a proxy for shared geometry (P0.2); whole-component assignment with 0 pairwise fingerprint overlap across ablation60/holdout4/finals_reserve.",
        "summary": summary,
        "files": file_meta,
    }
    meta_path = HERE / "splits_p4_meta.json"
    meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
