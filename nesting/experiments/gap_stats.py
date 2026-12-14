# Đo khoảng hở mảnh-mảnh gần nhất (và tới mép) trong output đã có.
import json, sys, numpy as np, shapely
from shapely.geometry import Polygon
sys.path.insert(0, sys.argv[1])
from validator import validate_input, fit_rigid
run, data = sys.argv[2], sys.argv[3]
import glob, os
allnn = []
for f in sorted(glob.glob(run + '/outputs/*.json')):
    inp = json.load(open(os.path.join(data, os.path.basename(f))))
    spec = validate_input(inp); out = json.load(open(f))
    G = [Polygon(fit_rigid(spec['types'][p['piece_id']]['verts'], p['vertices'])[0]) for p in out['placements']]
    if len(G) < 2: continue
    g = np.array(G, dtype=object); tree = shapely.STRtree(g)
    nn = []
    for i, p in enumerate(g):
        idx = tree.query(p.buffer(30), predicate='intersects')
        idx = idx[idx != i]
        nn.append(shapely.distance(p, g[idx]).min() if len(idx) else 30.0)
    nn = np.array(nn); allnn.append(nn)
    A = sum(x.area for x in G)
    print(os.path.basename(f), 'pieces', len(G), 'nn-gap median %.2f p10 %.2f p90 %.2f' % tuple(np.percentile(nn, [50, 10, 90])),
          'area of 1mm-perimeter-strip/area %.3f' % (sum(x.length for x in G) / A))
a = np.concatenate(allnn); print('ALL median %.2f mean %.2f p25 %.2f p75 %.2f' % (np.median(a), a.mean(), *np.percentile(a, [25, 75])))
