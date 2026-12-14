import json, sys, os, glob, numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
sys.path.insert(0, sys.argv[1])
from validator import validate_input, fit_rigid
run, data = sys.argv[2], sys.argv[3]
for f in sorted(glob.glob(run + '/outputs/*.json')):
    inp = json.load(open(os.path.join(data, os.path.basename(f))))
    spec = validate_input(inp); out = json.load(open(f))
    G = [Polygon(fit_rigid(spec['types'][p['piece_id']]['verts'], p['vertices'])[0]) for p in out['placements']]
    A = sum(g.area for g in G); xmax = max(g.bounds[2] for g in G)
    ch = sum(g.convex_hull.area for g in G)
    print(os.path.basename(f), 'used_len %.0f' % xmax, 'dens_in_used %.3f' % (A / (xmax * 1500)),
          'set_len_equiv %.0f' % (spec['set_area'] / 1500 / (A / (xmax * 1500))), 'leftover %.0f' % (6000 - xmax),
          'piece/hull %.3f' % (A / ch))
