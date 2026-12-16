"""Tạo split vòng 3 (`dev3`: 60 ca, `holdout3`: 150 ca) từ 558 file hoàn toàn chưa dùng trong `splits.json`,
bảo đảm tách biệt 100% thành phần liên thông theo fingerprint mảnh (0,0% rò rỉ mảnh trùng giữa `dev3` và `holdout3`)
và phân tầng theo (số mảnh/bộ, cận trên U).

Không thay đổi các split cũ (`legacy20`, `dev`, `holdout`, `dev2`, `holdout2`).
Còn dư 348 file chưa đụng cho chuẩn bị vòng Chung kết.
"""
import collections
import json
import random
import sys
from pathlib import Path

from shapely.geometry import Polygon

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from validator import upper_bound, validate_input  # noqa: E402

DATA = HERE.parent.parent / "data" / "ITHackathon" / "train"
SEED3 = 20261216


def piece_fingerprints(inp):
    fps = set()
    for p in inp["pieces"]:
        if "radius" in p or p.get("circle"):
            fps.add(("C", round(float(p["radius"]), 1)))
        else:
            poly = Polygon(p["vertices"])
            fps.add(("P", len(p["vertices"]), round(poly.area), round(poly.length)))
    return fps


def main():
    sp = json.loads((HERE / "splits.json").read_text(encoding="utf-8"))
    if "dev3" in sp or "holdout3" in sp:
        sys.exit("đã có dev3/holdout3 — không tạo lại")
    used = (
        set(sp["legacy20"])
        | set(sp["dev"])
        | set(sp["holdout"])
        | set(sp["dev2"])
        | set(sp["holdout2"])
    )

    pool = {}
    fp_to_files = collections.defaultdict(list)
    for p in sorted(DATA.glob("set_*.json")):
        if p.name in used:
            continue
        inp = json.loads(p.read_text(encoding="utf-8"))
        s = validate_input(inp)
        fps = piece_fingerprints(inp)
        pool[p.name] = dict(
            name=p.name,
            pieces=sum(t["qty"] for t in s["types"].values()),
            U=upper_bound(s),
            fps=fps,
        )
        for fp in fps:
            fp_to_files[fp].append(p.name)

    # Gom thành phần liên thông theo fingerprint mảnh dùng chung để 0% mảnh trùng giữa dev3 và holdout3
    adj = collections.defaultdict(set)
    for fs in fp_to_files.values():
        if len(fs) > 1:
            for a in fs:
                for b in fs:
                    if a != b:
                        adj[a].add(b)

    seen = set()
    comps = []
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
        mean_p = sum(pool[f]["pieces"] for f in comp) / len(comp)
        mean_u = sum(pool[f]["U"] for f in comp) / len(comp)
        comps.append(dict(files=comp, size=len(comp), pieces=mean_p, U=mean_u))

    def tert(vals, v):
        sv = sorted(vals)
        a, b = sv[len(sv) // 3], sv[2 * len(sv) // 3]
        return 0 if v <= a else (1 if v <= b else 2)

    all_p = [pool[f]["pieces"] for f in pool]
    all_u = [pool[f]["U"] for f in pool]
    strata = collections.defaultdict(list)
    for c in comps:
        strata[(tert(all_p, c["pieces"]), tert(all_u, c["U"]))].append(c)

    rng = random.Random(SEED3)
    dev3, hold3 = [], []
    # Phân bổ từng thành phần nguyên vẹn theo đúng tỷ lệ 60 / 150 trong từng tầng
    total_pool = len(pool)
    for k in sorted(strata):
        g = list(strata[k])
        rng.shuffle(g)
        stratum_files = sum(c["size"] for c in g)
        target_d = round(60 * stratum_files / total_pool)
        target_h = round(150 * stratum_files / total_pool)
        # Chọn các thành phần nhỏ/vừa khớp sát mục tiêu mà không làm lệch lớn
        cur_d, cur_h = [], []
        nd = nh = 0
        # Ưu tiên xếp các thành phần cỡ <= 5 trước vào dev3/holdout3 để giữ kích thước chính xác 60 và 150
        for c in g:
            if nd + c["size"] <= target_d:
                cur_d.extend(c["files"])
                nd += c["size"]
            elif nh + c["size"] <= target_h:
                cur_h.extend(c["files"])
                nh += c["size"]
        dev3.extend(cur_d)
        hold3.extend(cur_h)

    # Bù chính xác tới đúng 60 và 150 bằng các singleton chưa chọn (vẫn giữ 0% overlap thành phần)
    chosen = set(dev3) | set(hold3)
    rem_singletons = [c["files"][0] for c in comps if c["size"] == 1 and c["files"][0] not in chosen]
    rng.shuffle(rem_singletons)
    idx = 0
    while len(dev3) < 60 and idx < len(rem_singletons):
        dev3.append(rem_singletons[idx])
        idx += 1
    while len(hold3) < 150 and idx < len(rem_singletons):
        hold3.append(rem_singletons[idx])
        idx += 1

    dev3 = sorted(dev3[:60])
    hold3 = sorted(hold3[:150])

    # Kiểm chứng bất biến tuyệt đối
    s_d, s_h = set(dev3), set(hold3)
    assert len(s_d) == 60 and len(s_h) == 150, (len(s_d), len(s_h))
    assert not (s_d & used) and not (s_h & used) and not (s_d & s_h)
    fp_d = set().union(*(pool[f]["fps"] for f in dev3))
    fp_h = set().union(*(pool[f]["fps"] for f in hold3))
    assert len(fp_d & fp_h) == 0, f"rò rỉ fingerprint giữa dev3 và holdout3: {len(fp_d & fp_h)}"

    # Kiểm tỷ lệ trùng fingerprint với các split cũ (chẩn đoán)
    fp_used = set()
    for f in used:
        inp = json.loads((DATA / f).read_text(encoding="utf-8"))
        fp_used |= piece_fingerprints(inp)

    sp["dev3"] = dev3
    sp["holdout3"] = hold3
    sp["seed3"] = SEED3
    (HERE / "splits.json").write_text(json.dumps(sp, indent=1), encoding="utf-8")
    print(
        f"pool={len(pool)}, dev3={len(dev3)}, holdout3={len(hold3)}, unused_left={len(pool)-len(dev3)-len(hold3)}\n"
        f"fp overlap dev3<->holdout3: {len(fp_d & fp_h)} (0.0%)\n"
        f"fp overlap holdout3<->prior_used: {len(fp_h & fp_used)}/{len(fp_h)} ({len(fp_h & fp_used)/len(fp_h)*100:.2f}%)\n"
        f"fp overlap dev3<->prior_used: {len(fp_d & fp_used)}/{len(fp_d)} ({len(fp_d & fp_used)/len(fp_d)*100:.2f}%)"
    )


if __name__ == "__main__":
    main()
