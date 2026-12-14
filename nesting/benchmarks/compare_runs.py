"""So sánh ghép cặp hai run (cùng bộ case): tổng n/WA strict, thắng/thua từng ca, kiểm định dấu hai phía, hợp lệ, wall.

  python benchmarks/compare_runs.py results/runs/E08_A_dev60_t100 results/runs/E08_B_inc_dev60_t100
"""
import json
import sys
from math import comb
from pathlib import Path


def load(d):
    return {json.loads(x)["file"]: json.loads(x) for x in (Path(d) / "records.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()}


def sign_test(w, l):
    n = w + l
    if n == 0:
        return 1.0
    k = min(w, l)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


if __name__ == "__main__":
    A, B = load(sys.argv[1]), load(sys.argv[2])
    common = sorted(set(A) & set(B))
    w = l = 0
    rows = []
    for f in common:
        d = B[f]["n_strict"] - A[f]["n_strict"]
        w += d > 0
        l += d < 0
        if d:
            rows.append(f"{f}: {A[f]['n_strict']} -> {B[f]['n_strict']} ({d:+d})")
    tot = lambda R, k: sum(R[f][k] for f in common)  # noqa: E731
    print(f"cases {len(common)} | n A {tot(A, 'n_strict')} B {tot(B, 'n_strict')} (diff {tot(B, 'n_strict') - tot(A, 'n_strict'):+d})")
    print(f"WA_strict A {tot(A, 'WA_strict'):,.2f} B {tot(B, 'WA_strict'):,.2f}")
    print(f"wins {w} losses {l} ties {len(common) - w - l} | sign test p = {sign_test(w, l):.4f}")
    print(f"valid A {sum(A[f]['valid'] for f in common)} B {sum(B[f]['valid'] for f in common)} | "
          f"wall max A {max(A[f]['wall_s'] for f in common):.1f} B {max(B[f]['wall_s'] for f in common):.1f} | "
          f"timed_out A {sum(A[f]['timed_out'] for f in common)} B {sum(B[f]['timed_out'] for f in common)}")
    print("\n".join(rows))
