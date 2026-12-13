"""Regression + differential tests cho validator độc lập (P0 §3.1, §3.3).

Chạy:  cd nesting && python -m pytest tests -q
Đơn vị là mm, tấm vải đúng đề L=6000, W=1500 (trừ khi ghi rõ).
"""
import json
import math
import random
from pathlib import Path

import numpy as np
import pytest
from shapely.geometry import Point, Polygon

import checker as legacy
from validator import (EPS, GAP, check, gap_violations, gap_violations_bruteforce, load_json_strict,
                       score_output, validate_input)

NEST = Path(__file__).resolve().parents[1]
L, W = 6000, 1500
SQ = [[0, 0], [10, 0], [10, 10], [0, 10]]


def inp(*pieces):
    return {"L": L, "W": W, "pieces": list(pieces)}


def poly(pid, verts, q=1):
    return {"id": pid, "quantity": q, "vertices": verts}


def circ(pid, r, q=1):
    return {"id": pid, "quantity": q, "radius": r}


def pv(pid, verts, sid=1):
    return {"set_id": sid, "piece_id": pid, "vertices": [list(map(float, v)) for v in verts]}


def pc(pid, c, sid=1):
    return {"set_id": sid, "piece_id": pid, "center": list(map(float, c))}


def rot(verts, deg, dx=0.0, dy=0.0):
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return [[c * x - s * y + dx, s * x + c * y + dy] for x, y in verts]


# ---------- §3.1 lỗi bỏ sót hình tròn của checker B0 ----------

def test_fixture_A_polygon_circle_overlap_both_orders():
    i = inp(poly("P", SQ), circ("C", 5))
    a, b = pv("P", SQ), pc("C", [14, 5])  # chồng 1 mm
    assert not check(i, {"placements": [a, b]})["valid"]
    assert not check(i, {"placements": [b, a]})["valid"]


def test_fixture_A_legacy_checker_is_order_dependent():
    """Ghi lại hành vi lỗi của B0 để không ai vô tình dùng lại checker cũ làm oracle."""
    i = inp(poly("P", SQ), circ("C", 5))
    a, b = pv("P", SQ), pc("C", [14, 5])
    res = [legacy.check_b0(i, {"placements": [a, b]})["valid"], legacy.check_b0(i, {"placements": [b, a]})["valid"]]
    assert res == [True, False]


def test_fixture_B_circle_circle_overlap_both_orders():
    i = inp(circ("A", 5), circ("B", 10))
    a, b = pc("A", [15, 20]), pc("B", [29, 20])  # tâm cách 14 < 15
    assert not check(i, {"placements": [a, b]})["valid"]
    assert not check(i, {"placements": [b, a]})["valid"]
    assert legacy.check_b0(i, {"placements": [a, b]})["valid"]  # B0 bỏ sót


@pytest.mark.parametrize("delta,ok", [(0.0, True), (-0.5e-6, True), (-2e-6, False), (1e-3, True), (-1e-3, False)])
def test_circle_circle_threshold(delta, ok):
    i = inp(circ("A", 5), circ("B", 10))
    d = 5 + 10 + GAP + delta
    out = {"placements": [pc("A", [100, 100]), pc("B", [100 + d, 100])]}
    assert check(i, out)["valid"] is ok


@pytest.mark.parametrize("delta,ok", [(0.0, True), (-0.5e-6, True), (-2e-6, False)])
def test_polygon_circle_threshold(delta, ok):
    i = inp(poly("P", SQ), circ("C", 5))
    out = {"placements": [pv("P", SQ, 1), pc("C", [10 + GAP + 5 + delta, 5])]}
    assert check(i, out)["valid"] is ok


@pytest.mark.parametrize("delta,ok", [(0.0, True), (-0.5e-6, True), (-2e-6, False)])
def test_polygon_polygon_threshold(delta, ok):
    i = inp(poly("P", SQ, 2))
    out = {"placements": [pv("P", SQ), pv("P", [[x + 10 + GAP + delta, y] for x, y in SQ])]}
    assert check(i, out)["valid"] is ok


def test_circle_inside_polygon_is_violation():
    big = [[0, 0], [100, 0], [100, 100], [0, 100]]
    i = inp(poly("P", big), circ("C", 5))
    assert not check(i, {"placements": [pv("P", big), pc("C", [50, 50])]})["valid"]
    assert not check(i, {"placements": [pc("C", [50, 50]), pv("P", big)]})["valid"]


def test_polygon_inside_circle_is_violation():
    i = inp(poly("P", SQ), circ("C", 100))
    out = {"placements": [pc("C", [200, 200]), pv("P", [[x + 195, y + 195] for x, y in SQ])]}
    assert not check(i, out)["valid"]


def test_polygon_inside_polygon_concavity():
    # chữ U; mảnh nhỏ nằm trong hõm, cách 1 mm => hợp lệ; cách 0.5 mm => vi phạm
    U = [[0, 0], [30, 0], [30, 30], [20, 30], [20, 10], [10, 10], [10, 30], [0, 30]]
    s = [[0, 0], [8, 0], [8, 8], [0, 8]]
    i = inp(poly("U", U), poly("S", s))
    ok = {"placements": [pv("U", U), pv("S", [[x + 11, y + 11] for x, y in s])]}
    bad = {"placements": [pv("U", U), pv("S", [[x + 10.5, y + 11] for x, y in s])]}
    assert check(i, ok)["valid"]
    assert not check(i, bad)["valid"]


@pytest.mark.parametrize("cx,ok", [(5.0, True), (5.0 - 0.5e-6, True), (5.0 - 2e-6, False), (L - 5.0, True),
                                   (L - 5.0 + 2e-6, False)])
def test_circle_wall(cx, ok):
    i = inp(circ("C", 5))
    assert check(i, {"placements": [pc("C", [cx, 700])]})["valid"] is ok


def test_polygon_touching_walls_valid():
    big = [[0, 0], [L, 0], [L, W], [0, W]]
    assert check(inp(poly("P", big)), {"placements": [pv("P", big)]})["valid"]


# ---------- §3.3 schema / contract ----------

def test_empty_placements_valid_zero():
    r = check(inp(poly("P", SQ)), {"placements": []})
    assert r["valid"] and r["n_strict"] == 0 and r["WA_strict"] == L * W


@pytest.mark.parametrize("out", [[], {}, {"placements": None}, {"placements": {}}, "x", None])
def test_bad_top_level(out):
    r = check(inp(poly("P", SQ)), out)
    assert not r["valid"] and r["n_strict"] == 0


@pytest.mark.parametrize("sid", [True, "1", None, 1.0, -1])
def test_bad_set_id(sid):
    p = pv("P", SQ)
    p["set_id"] = sid
    assert not check(inp(poly("P", SQ)), {"placements": [p]})["valid"]


def test_nan_inf_rejected_by_strict_loader():
    for txt in ['{"placements":[{"set_id":1,"piece_id":"C","center":[NaN,5]}]}',
                '{"placements":[{"set_id":1,"piece_id":"C","center":[Infinity,5]}]}']:
        with pytest.raises(ValueError):
            load_json_strict(txt)


def test_nan_in_object_rejected():
    assert not check(inp(circ("C", 5)), {"placements": [pc("C", [float("nan"), 5])]})["valid"]


def test_wrong_vertex_count_and_missing_fields():
    i = inp(poly("P", SQ))
    assert not check(i, {"placements": [pv("P", SQ[:3])]})["valid"]
    assert not check(i, {"placements": [{"set_id": 1, "piece_id": "P"}]})["valid"]
    assert not check(i, {"placements": [{"set_id": 1, "piece_id": "Q", "vertices": SQ}]})["valid"]
    assert not check(inp(circ("C", 5)), {"placements": [{"set_id": 1, "piece_id": "C", "center": [5]}]})["valid"]


def test_mirror_and_scale_rejected_rotation_accepted():
    T = [[0, 0], [40, 0], [10, 25]]  # tam giác lệch, không đối xứng
    i = inp(poly("T", T))
    mirrored = [[-x + 100, y + 100] for x, y in T]
    scaled = [[1.001 * x + 100, 1.001 * y + 100] for x, y in T]
    rotated = rot(T, 37.123456789, 200, 300)
    assert not check(i, {"placements": [pv("T", mirrored)]})["valid"]
    assert not check(i, {"placements": [pv("T", scaled)]})["valid"]
    assert check(i, {"placements": [pv("T", rotated)]})["valid"]


def test_vertex_order_must_match():
    T = [[0, 0], [40, 0], [10, 25]]
    i = inp(poly("T", T))
    shifted = rot(T, 10, 200, 300)
    shifted = shifted[1:] + shifted[:1]  # cùng hình, khác thứ tự đỉnh
    assert not check(i, {"placements": [pv("T", shifted)]})["valid"]


def test_large_offset_input_coordinates():
    T = [[1e6 + x, -2e6 + y] for x, y in [[0, 0], [40, 0], [40.5, 20.25], [10, 25]]]
    i = inp(poly("T", T))
    placed = rot([[x - 1e6, y + 2e6] for x, y in T], 123.4, 500, 500)
    assert check(i, {"placements": [pv("T", placed)]})["valid"]


def test_incomplete_set_and_raw_vs_strict():
    i = inp(poly("P", SQ, 2))
    out = {"placements": [pv("P", SQ, 1), pv("P", [[x + 20, y] for x, y in SQ], 1),
                          pv("P", [[x + 40, y] for x, y in SQ], 2)]}  # bộ 2 thiếu mảnh
    r = check(i, out)
    assert not r["valid"] and r["n_raw"] == 1 and r["n_strict"] == 0 and r["WA_strict"] == L * W


def test_input_validation():
    with pytest.raises(Exception):
        validate_input(inp(poly("P", list(reversed(SQ)))))  # CW
    with pytest.raises(Exception):
        validate_input(inp(poly("P", SQ), poly("P", SQ)))  # trùng id
    with pytest.raises(Exception):
        validate_input(inp(poly("P", [[0, 0], [10, 10], [10, 0], [0, 10]])))  # tự cắt
    with pytest.raises(Exception):
        validate_input(inp({"id": "X", "quantity": 1, "radius": 5, "vertices": SQ}))
    with pytest.raises(Exception):
        validate_input(inp({"id": "X", "quantity": 0, "radius": 5}))


def test_score_output_missing_and_timeout(tmp_path):
    i = inp(poly("P", SQ))
    assert score_output(i, None)["WA_strict"] == L * W
    p = tmp_path / "o.json"
    p.write_text(json.dumps({"placements": [pv("P", SQ)]}))
    assert score_output(i, p)["n_strict"] == 1
    assert score_output(i, p, timed_out=True)["n_strict"] == 0
    p.write_text('{"placements":[{"set_id":1,"piece_id":"P","vertices":[[0,0],[10,0],[10,NaN],[0,10]]}]}')
    assert not score_output(i, p)["valid"]


# ---------- differential: broad-phase vs brute force, bất biến hoán vị ----------

def random_layout(rng, m):
    geoms, rads = [], []
    for _ in range(m):
        x, y = rng.uniform(0, 300), rng.uniform(0, 300)
        if rng.random() < 0.4:
            geoms.append(Point(x, y))
            rads.append(rng.choice([1, 2, 5, 20]))
        else:
            k = rng.randint(3, 9)
            R = rng.uniform(2, 25)
            angs = sorted(rng.uniform(0, 2 * math.pi) for _ in range(k))
            pts = [(x + R * rng.uniform(0.4, 1) * math.cos(a), y + R * rng.uniform(0.4, 1) * math.sin(a))
                   for a in angs]
            pg = Polygon(pts)
            if not pg.is_valid or pg.area < 1:
                pg = Polygon([(x, y), (x + 5, y), (x + 5, y + 5), (x, y + 5)])
            geoms.append(pg)
            rads.append(0.0)
    return geoms, rads


@pytest.mark.parametrize("seed", range(25))
def test_broadphase_matches_bruteforce_and_permutation(seed):
    rng = random.Random(seed)
    geoms, rads = random_layout(rng, 60)
    ref = {(i, j) for i, j, _ in gap_violations_bruteforce(geoms, rads)}
    got = {(i, j) for i, j, _ in gap_violations(geoms, rads)}
    assert got == ref
    perm = list(range(len(geoms)))
    rng.shuffle(perm)
    g2 = [geoms[p] for p in perm]
    r2 = [rads[p] for p in perm]
    got2 = {tuple(sorted((perm[i], perm[j]))) for i, j, _ in gap_violations(g2, r2)}
    assert got2 == ref


def test_near_gap_pairs_differential():
    """Các cặp tròn/tròn và tròn/đa giác ở sát ngưỡng 1 mm."""
    rng = random.Random(7)
    for _ in range(300):
        r1, r2 = rng.choice([1, 3, 50, 700]), rng.choice([1, 4, 30])
        d = r1 + r2 + GAP + rng.choice([-1e-3, -2e-6, -0.5e-6, 0, 0.5e-6, 1e-3])
        a = rng.uniform(0, 2 * math.pi)
        geoms = [Point(1000, 750), Point(1000 + d * math.cos(a), 750 + d * math.sin(a))]
        assert ({(i, j) for i, j, _ in gap_violations(geoms, [r1, r2])}
                == {(i, j) for i, j, _ in gap_violations_bruteforce(geoms, [r1, r2])})


# ---------- hồi quy: 20 lời giải cũ vẫn hợp lệ ----------

LEGACY = sorted((NEST / "results" / "solutions").glob("set_*.json"))


@pytest.mark.parametrize("path", LEGACY, ids=[p.stem for p in LEGACY])
def test_legacy_solutions_still_valid(path):
    i = load_json_strict((NEST.parent / "data" / "ITHackathon" / "train" / path.name).read_text(encoding="utf-8"))
    r = score_output(i, path)
    assert r["valid"], r["errors"][:3]
    assert r["n_strict"] >= 7
