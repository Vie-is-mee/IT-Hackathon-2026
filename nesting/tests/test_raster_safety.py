"""P0 §3.2: mặt nạ raster phải phủ mọi tâm ô cách hình thật <= g/2 + h*sqrt(2)/2.

Đây là điều kiện đủ của lập luận "hai mặt nạ không chồng => hai mảnh thật cách nhau >= g".
B0 vi phạm với hình tròn: Orientation (buffer quad_segs=32) khi r lớn, compact.raster (quad_segs=8) từ r~10.
"""
import json
import math
from pathlib import Path

import numpy as np
import pytest
import shapely
from shapely.geometry import Polygon

import solver
from compact import Layout
from solver import GAP, Orientation, Packer

DATA = Path(__file__).resolve().parents[2] / "data" / "ITHackathon" / "train"


def need_radius(res):
    return GAP / 2 + res * math.sqrt(2) / 2


def missed_orientation(o, res):
    ny, nx = o.mask.shape
    xs = (np.arange(nx) + 0.5 - o.pad) * res
    ys = (np.arange(ny) + 0.5 - o.pad) * res
    X, Y = np.meshgrid(xs, ys)
    if o.local is None:
        r = o.ptype["radius"]
        d = np.hypot(X - r, Y - r) - r
    else:
        d = shapely.distance(Polygon(o.local), shapely.points(X.ravel(), Y.ravel())).reshape(X.shape)
    return int(((d <= need_radius(res)) & (o.mask < 0.5)).sum())


@pytest.mark.parametrize("res", [3.0, 4.0])
@pytest.mark.parametrize("r", [1, 7, 50, 200, 500, 749])
def test_orientation_circle_cover(res, r):
    t = {"id": "c", "qty": 1, "circle": True, "radius": r, "verts": None, "area": 0}
    assert missed_orientation(Orientation(t, 0.0, res), res) == 0


@pytest.mark.parametrize("res", [3.0, 4.0])
@pytest.mark.parametrize("name", ["set_000000.json", "set_000450.json", "set_000750.json"])
def test_orientation_polygon_cover(res, name):
    inp = json.loads((DATA / name).read_text(encoding="utf-8"))
    for p in inp["pieces"]:
        v = np.asarray(p["vertices"], float)
        t = {"id": p["id"], "qty": 1, "circle": False, "radius": None, "verts": v, "area": 0}
        for a in solver.candidate_angles(v, 3):
            assert missed_orientation(Orientation(t, a, res), res) == 0, (p["id"], a)


def missed_layout(inp, res, placements):
    pk = Packer(inp, res, 0, 800)
    lay = Layout(pk)
    for ti, ox, oy in placements:
        ori = pk.types[ti]["oris"][0]
        lay.sets.append(0)
        lay.oris.append(ori)
        lay.pos.append([ox, oy])
        lay.rad.append(ori.ptype["radius"] or 0.0)
        lay.geoms.append(Layout._geom(ori, ox, oy))
    grid, _ = lay.raster()
    P = pk.P
    gy, gx = grid.shape
    X, Y = np.meshgrid((np.arange(gx) - P + 0.5) * res, (np.arange(gy) - P + 0.5) * res)
    pts = shapely.points(X.ravel(), Y.ravel())
    miss = 0
    for g, r in zip(lay.geoms, lay.rad):
        d = (shapely.distance(g, pts) - r).reshape(X.shape)
        miss += int(((d <= need_radius(res)) & (grid < 0.5)).sum())
    return miss


@pytest.mark.parametrize("res", [3.0, 4.0])
@pytest.mark.parametrize("r", [1, 10, 50, 200])
def test_layout_raster_circle_cover(res, r):
    inp = {"L": 6000, "W": 1500, "pieces": [{"id": "c", "quantity": 1, "radius": r}]}
    assert missed_layout(inp, res, [(0, 123.37, 201.91), (0, 1500.2, 700.05)]) == 0


def test_layout_raster_polygon_cover():
    inp = json.loads((DATA / "set_000000.json").read_text(encoding="utf-8"))
    assert missed_layout(inp, 4.0, [(i, 100 + 400 * i + 0.37, 300.11) for i in range(len(inp["pieces"]))]) == 0
