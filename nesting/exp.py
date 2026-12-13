"""Thử một cấu hình trên nhiều file: python exp.py res extra back order group beta files..."""
import json, sys, time
import numpy as np
from solver import Packer
from checker import check
res, extra, back, order, group, beta = float(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), sys.argv[4], int(sys.argv[5]), float(sys.argv[6])
us, ts = [], []
for f in sys.argv[7:]:
    inp = json.load(open(f))
    t = time.time()
    pk = Packer(inp, res, extra, back); pk.beta = beta
    full = pk.run(int(inp['L'] * inp['W'] // pk.set_area), order, None, np.random.default_rng(0), group)
    out = pk.to_output(full)
    r = check(inp, out)
    ts.append(time.time() - t); us.append(r['utilization'])
    print(f.split('/')[-1], r['n'], round(r['utilization'], 4), r['valid'], round(ts[-1], 1), flush=True)
print('MEAN util', round(float(np.mean(us)), 4), 'time', round(float(np.mean(ts)), 1))
