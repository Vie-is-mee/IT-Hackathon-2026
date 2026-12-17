"""Script phân tích thống kê đăng ký trước cho Trụ cột 4 (Codex P1.3 & P1.5 — đóng băng TRƯỚC khi xem kết quả).

Mọi chỉ số tuân thủ nghiêm:
  - Điểm kết cục chính: tổng tiết kiệm vải thừa strict ghép cặp `D_i = WA_base,i - WA_cand,i` (dương = `cand` tốt hơn),
    bao gồm cả ca lỗi/quá hạn (`n_strict = 0, WA_strict = L * W`).
  - Độ bất định chính: **paired component-cluster bootstrap** (10.000 lần lấy mẫu lại có hoàn lại trên các
    thành phần liên thông fingerprint mảnh trong `splits_p4_meta.json`, giữ nguyên trọng số số ca trong mỗi cụm;
    khoảng tin cậy percentile 95%). Ghi rõ số cụm `K` và kích thước cụm lớn nhất.
  - Chỉ số phụ (mô tả cấp ca): `Σn_strict`, `util_strict`, `W/L/T` theo `WA_strict` (ngưỡng 0,01 mm²),
    exact two-sided sign test `p`, tiết kiệm diện tích tuyệt đối (`m²`), `p50/p95/p99/max` wall time,
    phân loại 4 lớp (`valid_pos / valid_zero / invalid / timeout`), tỷ lệ fallback raster, lượt SLP thử/cứu.
  - Tách riêng phân tầng `novel` và `prior_overlap` theo P0.2.
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import random
import statistics
import sys
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
META_PATH = HERE / "splits_p4_meta.json"
SPLITS_PATH = HERE / "splits.json"
PLATE_MM2 = 6000.0 * 1500.0
BOOT_B = 10_000
BOOT_SEED = 20261217


def pct(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] * (hi - pos) + sorted_vals[hi] * (pos - lo)


def exact_sign_p(w: int, l: int) -> float:
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n))


def cluster_bootstrap_sum_ci(
    files: List[str],
    diffs: Dict[str, float],
    comp_map: Dict[str, str],
    n_boot: int = BOOT_B,
    seed: int = BOOT_SEED,
) -> Tuple[float, float, float, int, int]:
    """Lấy mẫu lại nguyên cụm thành phần liên thông -> (sum_obs, ci_lo, ci_hi, K, max_cluster)."""
    by_c: Dict[str, List[float]] = collections.defaultdict(list)
    for fn in files:
        by_c[comp_map[fn]].append(diffs[fn])
    clusters = sorted(by_c.keys())
    c_sums = [sum(by_c[c]) for c in clusters]
    k = len(clusters)
    max_sz = max(len(by_c[c]) for c in clusters) if clusters else 0
    obs = sum(c_sums)
    if k == 0:
        return 0.0, 0.0, 0.0, 0, 0
    rng = random.Random(seed)
    draws = []
    for _ in range(n_boot):
        s = 0.0
        for _j in range(k):
            s += c_sums[rng.randrange(k)]
        draws.append(s)
    draws.sort()
    return obs, pct(draws, 0.025), pct(draws, 0.975), k, max_sz


def load_all_records(roots: List[Path], split_files: List[str], arms: List[str]) -> Dict[Tuple[str, str], dict]:
    recs: Dict[Tuple[str, str], dict] = {}
    for root in roots:
        for rp in sorted(root.rglob("records.jsonl")):
            for ln in rp.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                r = json.loads(ln)
                key = (r["file"], r["arm"])
                if key in recs:
                    raise RuntimeError(f"Trùng bản ghi {key} khi gộp (tệp {rp})")
                recs[key] = r
    expected = {(f, a) for f in split_files for a in arms}
    missing = expected - set(recs.keys())
    extra = set(recs.keys()) - expected
    if missing or extra:
        raise RuntimeError(f"Thiếu/thừa bản ghi tổng: missing={len(missing)}, extra={len(extra)}")
    return recs


def summarize_arm(files: List[str], recs: Dict[Tuple[str, str], dict], arm: str) -> dict:
    rs = [recs[(f, arm)] for f in files]
    walls = sorted(r["wall_s"] for r in rs)
    rss = [r.get("peak_rss_mb") or 0.0 for r in rs]
    oc = collections.Counter(r["outcome"] for r in rs)
    sum_wa = sum(r["WA_strict"] for r in rs)
    sum_n = sum(r["n_strict"] for r in rs)
    tot_plate = len(files) * PLATE_MM2
    return {
        "arm": arm,
        "cases": len(files),
        "valid_pos": oc["valid_pos"],
        "valid_zero": oc["valid_zero"],
        "invalid": oc["invalid"],
        "timeout": oc["timeout"],
        "sum_n_strict": sum_n,
        "sum_WA_mm2": round(sum_wa, 2),
        "sum_WA_m2": round(sum_wa / 1e6, 4),
        "util_strict_pct": round(100.0 * (1.0 - sum_wa / tot_plate), 4) if tot_plate else 0.0,
        "wall_p50": round(pct(walls, 0.50), 2),
        "wall_p95": round(pct(walls, 0.95), 2),
        "wall_p99": round(pct(walls, 0.99), 2),
        "wall_max": round(walls[-1], 2) if walls else 0.0,
        "rss_max_mb": round(max(rss), 1) if rss else 0.0,
        "raster_fallback": sum(1 for r in rs if r.get("raster_fallback")),
        "geo_triggered": sum(1 for r in rs if r.get("geo_hits")),
        "slp_attempted": sum(1 for r in rs if r.get("slp_attempted")),
        "slp_rescued": sum(1 for r in rs if r.get("slp_rescued")),
    }


def compare_pair(
    files: List[str],
    recs: Dict[Tuple[str, str], dict],
    base: str,
    cand: str,
    comp_map: Dict[str, str],
) -> dict:
    # D_i = WA_base - WA_cand (dương = cand tiết kiệm vải thừa hơn!)
    diffs = {f: recs[(f, base)]["WA_strict"] - recs[(f, cand)]["WA_strict"] for f in files}
    w = l = t = 0
    for f in files:
        d = diffs[f]
        if d > 0.01:
            w += 1
        elif d < -0.01:
            l += 1
        else:
            t += 1
    obs, lo, hi, k, max_sz = cluster_bootstrap_sum_ci(files, diffs, comp_map)
    wa_base = sum(recs[(f, base)]["WA_strict"] for f in files)
    dn = sum(recs[(f, cand)]["n_strict"] - recs[(f, base)]["n_strict"] for f in files)
    return {
        "pair": f"{cand} vs {base}",
        "cases": len(files),
        "n_clusters": k,
        "largest_cluster": max_sz,
        "delta_n_strict": dn,
        "saved_WA_mm2": round(obs, 1),
        "saved_WA_m2": round(obs / 1e6, 4),
        "saved_WA_pct": round(100.0 * obs / wa_base, 3) if wa_base > 0 else 0.0,
        "ci95_lo_m2": round(lo / 1e6, 4),
        "ci95_hi_m2": round(hi / 1e6, 4),
        "mean_saved_WA_mm2": round(obs / len(files), 1) if files else 0.0,
        "W": w, "L": l, "T": t,
        "sign_p_two_sided": round(exact_sign_p(w, l), 6),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", required=True)
    ap.add_argument("--arms", required=True, help="Danh sách arm cách nhau bằng dấu phẩy")
    ap.add_argument("--dirs", nargs="+", required=True)
    ap.add_argument("--pairs", default="", help="Các cặp cand:base cách nhau bằng dấu phẩy")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    sp = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    files = list(sp[args.split])
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    recs = load_all_records([Path(d) for d in args.dirs], files, arms)

    meta = json.loads(META_PATH.read_text(encoding="utf-8")) if META_PATH.is_file() else {"files": {}}
    fmeta = meta.get("files", {})
    comp_map = {f: (fmeta[f]["component_id"] if f in fmeta else f) for f in files}
    novel_files = [f for f in files if f in fmeta and not fmeta[f]["prior_overlap"]]
    ov_files = [f for f in files if f in fmeta and fmeta[f]["prior_overlap"]]

    arm_rows = [summarize_arm(files, recs, a) for a in arms]
    pair_specs = [tuple(p.split(":")) for p in args.pairs.split(",") if ":" in p]
    pair_rows = []
    for cand, base in pair_specs:
        row = compare_pair(files, recs, base, cand, comp_map)
        if novel_files:
            row["novel"] = compare_pair(novel_files, recs, base, cand, comp_map)
        if ov_files:
            row["prior_overlap"] = compare_pair(ov_files, recs, base, cand, comp_map)
        pair_rows.append(row)

    report = {
        "split": args.split,
        "cases": len(files),
        "novel_cases": len(novel_files),
        "prior_overlap_cases": len(ov_files),
        "arms": arm_rows,
        "comparisons": pair_rows,
        "note": "D_i = WA_base,i - WA_cand,i (positive = cand saves waste). CI = 10,000 paired component-cluster bootstrap percentile 95%. Exact sign test is a case-level descriptive sensitivity analysis.",
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.out_json:
        Path(args.out_json).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
