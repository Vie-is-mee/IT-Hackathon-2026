"""Sinh & chạy bộ kiểm thử tổng quát hóa ngoài phân phối (OOD Generalization Suite — 83 ca thuộc 9 họ).

Mọi ca được sinh tất định (deterministic, không dùng dữ liệu ngoài) bám sát giới hạn đề thi:
`L = 6000, W = 1500, 1..30 loại, 1..40 mảnh/bộ, 3..256 đỉnh, radius nguyên >= 1`.

Cách chạy:
    python benchmarks/gen_ood_suite.py --dump-dir I:/tmp/ood_suite
    python benchmarks/gen_ood_suite.py --run --time 8 --workers 2 --out I:/tmp/ood_report.json
"""
import argparse
import json
import math
import pathlib
import random
import sys
import tempfile
import time

NEST_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(NEST_DIR) not in sys.path:
    sys.path.insert(0, str(NEST_DIR))

import validator

L_STD = 6000
W_STD = 1500


def _r6(x):
    return round(float(x), 6)


def _rect(w, h, x0=0.0, y0=0.0):
    return [[_r6(x0), _r6(y0)], [_r6(x0 + w), _r6(y0)], [_r6(x0 + w), _r6(y0 + h)], [_r6(x0), _r6(y0 + h)]]


def _rot_poly(verts, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    out = [[_r6(c * x - s * y), _r6(s * x + c * y)] for x, y in verts]
    mx = min(p[0] for p in out)
    my = min(p[1] for p in out)
    return [[_r6(x - mx), _r6(y - my)] for x, y in out]


def _shift_poly(verts, dx, dy):
    return [[_r6(x + dx), _r6(y + dy)] for x, y in verts]


def _u_shape(w, h, wall):
    return [
        [0.0, 0.0], [w, 0.0], [w, h], [w - wall, h],
        [w - wall, wall], [wall, wall], [wall, h], [0.0, h],
    ]


def _l_shape(w, h, tw, th):
    return [[0.0, 0.0], [w, 0.0], [w, th], [tw, th], [tw, h], [0.0, h]]


def _t_shape(w, h, stem_w, bar_h):
    sx = (w - stem_w) / 2.0
    return [
        [sx, 0.0], [sx + stem_w, 0.0], [sx + stem_w, h - bar_h], [w, h - bar_h],
        [w, h], [0.0, h], [0.0, h - bar_h], [sx, h - bar_h],
    ]


def _star_poly(n_pts, r_outer, r_inner):
    verts = []
    for i in range(2 * n_pts):
        ang = math.pi * i / n_pts
        r = r_outer if (i % 2 == 0) else r_inner
        verts.append([_r6(r_outer + r * math.cos(ang)), _r6(r_outer + r * math.sin(ang))])
    return verts


def _wavy_poly(n_verts, rx, ry, amp=0.12, freq=5):
    verts = []
    for i in range(n_verts):
        ang = 2.0 * math.pi * i / n_verts
        scale = 1.0 + amp * math.sin(freq * ang)
        verts.append([_r6(rx * 1.2 + rx * scale * math.cos(ang)), _r6(ry * 1.2 + ry * scale * math.sin(ang))])
    return verts


def generate_ood_cases():
    """Trả danh sách 83 bộ kiểm thử OOD: `[{"name", "family", "input", "known_min_n", "expect_zero", "strict_input"}]`."""
    cases = []

    def add(name, family, pieces, known_min_n=1, expect_zero=False, strict_input=True, L=L_STD, W=W_STD):
        cases.append({
            "name": name,
            "family": family,
            "input": {"L": L, "W": W, "pieces": pieces},
            "known_min_n": known_min_n,
            "expect_zero": expect_zero,
            "strict_input": strict_input,
        })

    # --- 1. Circles (12 cases) ---
    add("circle_r750_exact3", "circles", [{"id": "C750", "quantity": 1, "radius": 750}], known_min_n=3)
    add("circle_r749", "circles", [{"id": "C749", "quantity": 1, "radius": 749}], known_min_n=3)
    add("circle_r500", "circles", [{"id": "C500", "quantity": 1, "radius": 500}], known_min_n=5)
    add("circle_r300", "circles", [{"id": "C300", "quantity": 1, "radius": 300}], known_min_n=18)
    add("circle_r150", "circles", [{"id": "C150", "quantity": 1, "radius": 150}], known_min_n=80)
    add("circle_r50_qty4", "circles", [{"id": "C50", "quantity": 4, "radius": 50}], known_min_n=180)
    add("circle_r10_qty10", "circles", [{"id": "C10", "quantity": 10, "radius": 10}], known_min_n=1000)
    add("circle_r1_cap", "circles", [{"id": "C1", "quantity": 1, "radius": 1}], known_min_n=10000)
    add("circle_two_radii", "circles", [
        {"id": "CB", "quantity": 1, "radius": 250},
        {"id": "CS", "quantity": 2, "radius": 90},
    ], known_min_n=10)
    add("circle_plus_rect", "circles", [
        {"id": "C200", "quantity": 1, "radius": 200},
        {"id": "R1", "quantity": 2, "vertices": _rect(300, 180)},
    ], known_min_n=15)
    add("circle_plus_L", "circles", [
        {"id": "C120", "quantity": 2, "radius": 120},
        {"id": "L1", "quantity": 1, "vertices": _l_shape(420, 320, 140, 120)},
    ], known_min_n=15)
    add("circle_r374_qty2", "circles", [{"id": "C374", "quantity": 2, "radius": 374}], known_min_n=7)

    # --- 2. Exact-fit & knife-edge 1.0 mm gap (10 cases) ---
    add("exact_6000x1500", "exact_fit", [{"id": "FULL", "quantity": 1, "vertices": _rect(6000, 1500)}], known_min_n=1)
    add("exact_2999p5x1500", "exact_fit", [{"id": "HALF", "quantity": 1, "vertices": _rect(2999.5, 1500)}], known_min_n=2)
    add("exact_1999p3x1500", "exact_fit", [{"id": "THIRD", "quantity": 1, "vertices": _rect(1999.333333, 1500)}], known_min_n=3)
    add("exact_1500x1500", "exact_fit", [{"id": "SQ1500", "quantity": 1, "vertices": _rect(1500, 1500)}], known_min_n=3)
    add("exact_6000x749p5", "exact_fit", [{"id": "STRIP2", "quantity": 1, "vertices": _rect(6000, 749.5)}], known_min_n=2)
    add("exact_rot90_1500x6000", "exact_fit", [{"id": "FULLR", "quantity": 1, "vertices": _rect(1500, 6000)}], known_min_n=1)
    add("exact_2999p5x749p5", "exact_fit", [{"id": "QUAD", "quantity": 1, "vertices": _rect(2999.5, 749.5)}], known_min_n=4)
    add("exact_1499p25x1500", "exact_fit", [{"id": "FOUR", "quantity": 1, "vertices": _rect(1499.25, 1500)}], known_min_n=4)
    add("exact_tight_L_h1500", "exact_fit", [{"id": "LH1500", "quantity": 1, "vertices": _l_shape(1200, 1500, 400, 400)}], known_min_n=4)
    add("exact_tight_trap_h1500", "exact_fit", [
        {"id": "TRAP", "quantity": 1, "vertices": [[0.0, 0.0], [1000.0, 0.0], [700.0, 1500.0], [100.0, 1500.0]]},
    ], known_min_n=5)

    # --- 3. Concave U/C/L/T cavities with nested small pieces (10 cases) ---
    for idx, (w, h, wall, sw, sh) in enumerate([
        (600, 500, 90, 380, 360),
        (700, 600, 100, 460, 450),
        (500, 450, 80, 300, 320),
    ]):
        add(f"cavity_U_{idx}", "concave_cavity", [
            {"id": "U", "quantity": 1, "vertices": _u_shape(w, h, wall)},
            {"id": "IN", "quantity": 1, "vertices": _rect(sw, sh)},
        ], known_min_n=8)
    for idx, (w, h, tw, th, sw, sh) in enumerate([
        (650, 550, 140, 140, 420, 340),
        (500, 500, 120, 120, 320, 320),
    ]):
        add(f"cavity_L_{idx}", "concave_cavity", [
            {"id": "L", "quantity": 2, "vertices": _l_shape(w, h, tw, th)},
            {"id": "SQ", "quantity": 2, "vertices": _rect(sw, sh)},
        ], known_min_n=5)
    add("cavity_T_mixed", "concave_cavity", [
        {"id": "T1", "quantity": 2, "vertices": _t_shape(520, 460, 150, 130)},
        {"id": "FILL", "quantity": 4, "vertices": _rect(160, 290)},
    ], known_min_n=8)
    add("cavity_U_circle", "concave_cavity", [
        {"id": "U", "quantity": 1, "vertices": _u_shape(560, 520, 80)},
        {"id": "C", "quantity": 1, "radius": 180},
    ], known_min_n=12)
    add("cavity_star8_small", "concave_cavity", [
        {"id": "ST", "quantity": 1, "vertices": _star_poly(8, 280, 110)},
        {"id": "DOT", "quantity": 4, "vertices": _rect(75, 75)},
    ], known_min_n=12)
    add("cavity_keyhole", "concave_cavity", [
        {"id": "KH", "quantity": 1, "vertices": [
            [0.0, 0.0], [500.0, 0.0], [500.0, 400.0], [320.0, 400.0],
            [320.0, 280.0], [420.0, 280.0], [420.0, 100.0], [80.0, 100.0],
            [80.0, 280.0], [180.0, 280.0], [180.0, 400.0], [0.0, 400.0],
        ]},
        {"id": "KEY", "quantity": 1, "vertices": _rect(280, 140)},
    ], known_min_n=15)
    add("cavity_double_notch", "concave_cavity", [
        {"id": "DN", "quantity": 2, "vertices": [
            [0.0, 0.0], [480.0, 0.0], [480.0, 340.0], [360.0, 340.0],
            [360.0, 140.0], [280.0, 140.0], [280.0, 340.0], [200.0, 340.0],
            [200.0, 140.0], [120.0, 140.0], [120.0, 340.0], [0.0, 340.0],
        ]},
        {"id": "PEG", "quantity": 4, "vertices": _rect(65, 170)},
    ], known_min_n=8)

    # --- 4. Oblique triangles, rhombi, parallelograms, rotated shapes (10 cases) ---
    add("oblique_right_tri", "oblique", [{"id": "RT", "quantity": 2, "vertices": [[0.0, 0.0], [520.0, 0.0], [0.0, 360.0]]}], known_min_n=15)
    add("oblique_acute_tri", "oblique", [{"id": "AT", "quantity": 3, "vertices": [[0.0, 0.0], [480.0, 0.0], [170.0, 390.0]]}], known_min_n=10)
    add("oblique_obtuse_tri", "oblique", [{"id": "OT", "quantity": 2, "vertices": [[0.0, 0.0], [460.0, 0.0], [640.0, 240.0]]}], known_min_n=15)
    add("oblique_rhombus30", "oblique", [{"id": "RH", "quantity": 2, "vertices": [[0.0, 0.0], [360.0, 0.0], [671.769145, 180.0], [311.769145, 180.0]]}], known_min_n=15)
    add("oblique_parallelogram", "oblique", [
        {"id": "PG", "quantity": 2, "vertices": [[0.0, 0.0], [420.0, 0.0], [560.0, 260.0], [140.0, 260.0]]},
        {"id": "TR", "quantity": 2, "vertices": [[0.0, 0.0], [140.0, 0.0], [140.0, 260.0]]},
    ], known_min_n=10)
    add("oblique_chevron", "oblique", [{"id": "CH", "quantity": 2, "vertices": [[0.0, 0.0], [260.0, 0.0], [420.0, 220.0], [260.0, 440.0], [0.0, 440.0], [160.0, 220.0]]}], known_min_n=10)
    add("oblique_rot37_rect", "oblique", [{"id": "R37", "quantity": 1, "vertices": _rot_poly(_rect(480, 290), 37.0)}], known_min_n=40)
    add("oblique_pentagon", "oblique", [{"id": "P5", "quantity": 2, "vertices": _wavy_poly(5, 220, 200, amp=0.0, freq=1)}], known_min_n=10)
    add("oblique_diag_only_strip", "oblique", [
        {"id": "DIAG", "quantity": 1, "vertices": _rot_poly(_rect(1800, 120), 45.0)},
    ], known_min_n=5)
    add("oblique_mixed_tris", "oblique", [
        {"id": "T1", "quantity": 2, "vertices": [[0.0, 0.0], [420.0, 0.0], [110.0, 310.0]]},
        {"id": "T2", "quantity": 2, "vertices": [[0.0, 0.0], [310.0, 110.0], [0.0, 420.0]]},
    ], known_min_n=10)

    # --- 5. High-vertex polygons (128–256 verts, 8 cases) ---
    for idx, (nv, rx, ry, amp, freq) in enumerate([
        (128, 220, 160, 0.08, 4),
        (180, 260, 180, 0.14, 6),
        (220, 240, 200, 0.18, 7),
        (256, 250, 170, 0.10, 5),
        (256, 300, 140, 0.15, 8),
        (256, 180, 180, 0.05, 3),
    ]):
        add(f"highverts_{nv}_{idx}", "high_verts", [
            {"id": f"HV{nv}", "quantity": 2, "vertices": _wavy_poly(nv, rx, ry, amp=amp, freq=freq)},
        ], known_min_n=5)
    add("highverts_256_pair", "high_verts", [
        {"id": "HV1", "quantity": 1, "vertices": _wavy_poly(256, 260, 170, amp=0.12, freq=5)},
        {"id": "HV2", "quantity": 2, "vertices": _wavy_poly(256, 150, 110, amp=0.10, freq=4)},
    ], known_min_n=8)
    add("highverts_star128", "high_verts", [
        {"id": "ST128", "quantity": 1, "vertices": _star_poly(128, 260, 210)},  # 256 vertices
    ], known_min_n=10)

    # --- 6. Max competition scale: 30 types / 40 pieces per set (8 cases) ---
    rng = random.Random(20261217)
    for idx in range(8):
        ps = []
        # 30 types, first 10 have qty=2, remaining 20 have qty=1 -> exact 40 pieces/set!
        for k in range(30):
            qty_k = 2 if k < 10 else 1
            if idx % 3 == 0:
                w_k = rng.randint(80, 260)
                h_k = rng.randint(60, 200)
                v_k = _rect(w_k, h_k)
            elif idx % 3 == 1:
                w_k = rng.randint(110, 260)
                h_k = rng.randint(100, 240)
                v_k = _l_shape(w_k, h_k, w_k * 0.4, h_k * 0.4) if (k % 2 == 0) else _wavy_poly(24, w_k * 0.45, h_k * 0.4, 0.08, 3)
            else:
                if k % 6 == 0:
                    ps.append({"id": f"P{k:02d}", "quantity": qty_k, "radius": rng.randint(45, 95)})
                    continue
                v_k = _wavy_poly(64 if k < 6 else 16, rng.randint(60, 140), rng.randint(50, 120), 0.1, 4)
            ps.append({"id": f"P{k:02d}", "quantity": qty_k, "vertices": v_k})
        add(f"maxscale_30t_40p_{idx}", "max_scale", ps, known_min_n=2)

    # --- 7. Ultra-thin / near-collinear polygons (8 cases) ---
    add("thin_needle_1200x12", "thin_slivers", [{"id": "N1", "quantity": 4, "vertices": _rect(1200, 12)}], known_min_n=20)
    add("thin_needle_2500x8", "thin_slivers", [{"id": "N2", "quantity": 2, "vertices": _rect(2500, 8)}], known_min_n=20)
    add("thin_wedge_900x20", "thin_slivers", [{"id": "W1", "quantity": 4, "vertices": [[0.0, 0.0], [900.0, 0.0], [0.0, 20.0]]}], known_min_n=10)
    add("thin_collinear_edges", "thin_slivers", [
        {"id": "COL", "quantity": 2, "vertices": [
            [0.0, 0.0], [100.0, 0.0], [200.0, 0.0], [400.0, 0.0],
            [400.0, 80.0], [400.0, 160.0], [200.0, 160.0], [0.0, 160.0], [0.0, 80.0],
        ]},
    ], known_min_n=20)
    add("thin_long_L", "thin_slivers", [{"id": "LL", "quantity": 2, "vertices": _l_shape(1400, 400, 25, 25)}], known_min_n=10)
    add("thin_mixed_strips", "thin_slivers", [
        {"id": "S1", "quantity": 3, "vertices": _rect(1800, 15)},
        {"id": "S2", "quantity": 3, "vertices": _rect(600, 18)},
    ], known_min_n=20)
    add("thin_rot22_needle", "thin_slivers", [{"id": "NR", "quantity": 3, "vertices": _rot_poly(_rect(1000, 16), 22.5)}], known_min_n=20)
    add("thin_bow_tie_concave", "thin_slivers", [
        {"id": "BT", "quantity": 2, "vertices": [[0.0, 0.0], [600.0, 0.0], [600.0, 40.0], [300.0, 12.0], [0.0, 40.0]]},
    ], known_min_n=20)

    # --- 8. Geometric invariance: shift, rotate, permute (4 bases × 3 = 12 cases) ---
    inv_bases = [
        ("inv_a", [
            {"id": "A", "quantity": 2, "vertices": _l_shape(420, 310, 140, 110)},
            {"id": "B", "quantity": 2, "vertices": _rect(260, 190)},
            {"id": "C", "quantity": 1, "vertices": [[0.0, 0.0], [340.0, 0.0], [120.0, 250.0]]},
        ]),
        ("inv_b", [
            {"id": "U1", "quantity": 1, "vertices": _u_shape(480, 380, 85)},
            {"id": "R1", "quantity": 2, "vertices": _rect(240, 190)},
        ]),
        ("inv_c", [
            {"id": "S1", "quantity": 2, "vertices": _wavy_poly(32, 180, 140, 0.12, 5)},
            {"id": "S2", "quantity": 2, "vertices": _rect(220, 150)},
        ]),
        ("inv_d", [
            {"id": "K1", "quantity": 1, "vertices": _t_shape(440, 380, 130, 110)},
            {"id": "K2", "quantity": 2, "vertices": [[0.0, 0.0], [280.0, 0.0], [350.0, 180.0], [70.0, 180.0]]},
        ]),
    ]
    for bname, bps in inv_bases:
        # 1) Huge coordinate shift (+1e6, -2e6)
        shifted = [{"id": p["id"], "quantity": p["quantity"], "vertices": _shift_poly(p["vertices"], 1_000_000.0, -2_000_000.0)} for p in bps]
        add(f"{bname}_shift1e6", "invariance", shifted, known_min_n=5)
        # 2) Input rotation by 37°
        rotated = [{"id": p["id"], "quantity": p["quantity"], "vertices": _rot_poly(p["vertices"], 37.0)} for p in bps]
        add(f"{bname}_rot37", "invariance", rotated, known_min_n=5)
        # 3) Piece order reversed + vertex cyclic shift by 2
        permuted = [
            {"id": p["id"], "quantity": p["quantity"], "vertices": p["vertices"][2:] + p["vertices"][:2]}
            for p in reversed(bps)
        ]
        add(f"{bname}_perm", "invariance", permuted, known_min_n=5)

    # --- 9. Impossible (known n = 0, 5 cases) ---
    add("imp_circle_r751", "impossible", [{"id": "BIGC", "quantity": 1, "radius": 751}], known_min_n=0, expect_zero=True)
    add("imp_rect_6200x100", "impossible", [{"id": "BIGR", "quantity": 1, "vertices": _rect(6200, 100)}], known_min_n=0, expect_zero=True)
    add("imp_sq_1501", "impossible", [{"id": "BIGS", "quantity": 1, "vertices": _rect(1501, 1501)}], known_min_n=0, expect_zero=True)
    add("imp_area_gt_LW", "impossible", [
        {"id": "A1", "quantity": 2, "vertices": _rect(4000, 1200)},  # 2 * 4.8M = 9.6M > 9.0M
    ], known_min_n=0, expect_zero=True)
    add("imp_gap_exceeds_L", "impossible", [
        {"id": "G1", "quantity": 2, "vertices": _rect(3000, 1500)},  # 2 * 3000 + 1 = 6001 > 6000!
    ], known_min_n=0, expect_zero=True)

    return cases


def main():
    ap = argparse.ArgumentParser(description="Sinh & chạy bộ kiểm thử OOD 83 ca ngoài phân phối train")
    ap.add_argument("--dump-dir", default="", help="Thư mục xuất 83 file JSON OOD")
    ap.add_argument("--run", action="store_true", help="Chạy solver thật trên các ca OOD")
    ap.add_argument("--family", default="", help="Chỉ chạy 1 họ cụ thể (vd. circles, exact_fit, impossible)")
    ap.add_argument("--time", type=float, default=8.0, help="Ngân sách mỗi ca (giây)")
    ap.add_argument("--workers", type=int, default=2, help="Số worker")
    ap.add_argument("--out", default="", help="Đường dẫn ghi báo cáo JSON")
    args = ap.parse_args()

    cases = generate_ood_cases()
    if args.family:
        cases = [c for c in cases if c["family"] == args.family]

    # Kiểm tra toàn bộ ca sinh ra đều hợp lệ `competition_strict`
    for c in cases:
        mode = "competition_strict" if c["strict_input"] else "research"
        validator.validate_input(c["input"], mode=mode)

    print(f"Generated & validated {len(cases)} OOD cases across {len(set(c['family'] for c in cases))} families.")

    if args.dump_dir:
        dd = pathlib.Path(args.dump_dir)
        dd.mkdir(parents=True, exist_ok=True)
        for c in cases:
            (dd / f"{c['name']}.json").write_text(json.dumps(c["input"]), encoding="utf-8")
        print(f"Dumped {len(cases)} files -> {dd}")

    if not args.run:
        return 0

    import solver
    rows = []
    n_invalid = n_timeout = n_below = 0
    with tempfile.TemporaryDirectory(prefix="ood_run_") as td:
        for idx, c in enumerate(cases):
            fb = {}
            t0 = time.monotonic()
            out = solver.solve(c["input"], time_limit=args.time, workers=args.workers, _fallback_box=fb)
            out_p = pathlib.Path(td) / f"{c['name']}.json"
            solver.dump(
                out, str(out_p), inp=c["input"],
                fallback_out=fb.get("out"),
                deadline=t0 + args.time - 0.1,
                verified_json=fb.get("verified_json"),
                verified_json_n=fb.get("verified_json_n", 0),
            )
            wall = time.monotonic() - t0
            rep = validator.score_output(c["input"], str(out_p))
            ok_valid = bool(rep["valid"])
            ok_to = wall <= args.time + 2.5
            n_s = int(rep["n_strict"])
            if c["expect_zero"]:
                ok_n = (n_s == 0)
            else:
                ok_n = (n_s >= c["known_min_n"])
            if not ok_valid:
                n_invalid += 1
            if not ok_to:
                n_timeout += 1
            if not ok_n:
                n_below += 1
            row = {
                "name": c["name"],
                "family": c["family"],
                "valid": ok_valid,
                "n_strict": n_s,
                "known_min_n": c["known_min_n"],
                "expect_zero": c["expect_zero"],
                "ok_n": ok_n,
                "wall_s": round(wall, 3),
                "engine": fb.get("engine_used", "unknown"),
                "errors": rep["errors"][:3],
            }
            rows.append(row)
            status = "PASS" if (ok_valid and ok_to and ok_n) else "FAIL"
            print(f"[{idx+1:02d}/{len(cases)}] {status} {c['name']:28s} ({c['family']:14s}) n={n_s:5d} (min={c['known_min_n']:5d}) wall={wall:5.2f}s eng={row['engine']}")

    summary = {
        "total": len(rows),
        "invalid": n_invalid,
        "timeout": n_timeout,
        "below_target": n_below,
        "rows": rows,
    }
    print(f"\nSUMMARY: total={len(rows)} invalid={n_invalid} timeout={n_timeout} below_target={n_below}")
    if args.out:
        pathlib.Path(args.out).write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if (n_invalid == 0 and n_timeout == 0 and n_below == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
