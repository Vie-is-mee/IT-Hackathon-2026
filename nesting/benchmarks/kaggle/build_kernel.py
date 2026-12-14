"""Đóng gói một thí nghiệm thành notebook Kaggle (CPU, private) để chạy benchmark ít nhiễu hơn laptop.

Code solver (nesting/*.py, benchmarks/*.py, experiments/*.py) được nhúng vào notebook dưới dạng tar.gz base64;
dữ liệu train lấy từ dataset private <owner>/<dataset> (gắn ở /kaggle/input/<dataset>/train).
Mỗi lệnh thí nghiệm là một cell riêng; cell cuối gói kết quả vào /kaggle/working/results.tgz.

Dùng:
  python benchmarks/kaggle/build_kernel.py --owner nguyenminhtric --slug nest-e04a --dataset nest-train-data \
      --out <thư_mục> --cmd "python experiments/omp_proto.py . DATA/set_000000.json 60 omp" --cmd "..."
Trong lệnh, DATA được thay bằng đường dẫn thư mục train trên Kaggle; lệnh chạy trong thư mục nesting.
"""
import argparse
import base64
import io
import json
import tarfile
from pathlib import Path

NEST = Path(__file__).resolve().parents[2]


def pack_code():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for pat in ["*.py", "pytest.ini", "benchmarks/*.py", "benchmarks/splits.json", "experiments/*.py"]:
            for p in sorted(NEST.glob(pat)):
                tf.add(p, arcname=str(p.relative_to(NEST)).replace("\\", "/"))
    return base64.b64encode(buf.getvalue()).decode()


_CID = 0


def cell(src):
    global _CID
    _CID += 1
    return {"cell_type": "code", "id": f"c{_CID:02d}", "execution_count": None, "metadata": {}, "outputs": [],
            "source": src.splitlines(keepends=True)}


def build(owner, slug, dataset, cmds, out, wheels=""):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    data = "/kaggle/working/data/ITHackathon/train"
    cells = [
        cell("import base64, io, tarfile, os, subprocess, sys, time\n"
             f"CODE = '{pack_code()}'\n"
             "W = '/kaggle/working/nesting'\n"
             "os.makedirs(W, exist_ok=True)\n"
             "tarfile.open(fileobj=io.BytesIO(base64.b64decode(CODE)), mode='r:gz').extractall(W)\n"
             "os.makedirs('/kaggle/working/data/ITHackathon', exist_ok=True)\n"
             "import glob\n"
             "hits = glob.glob('/kaggle/input/**/set_000000.json', recursive=True)\n"
             "DATA = os.path.dirname(hits[0])\n"
             "if not os.path.exists('/kaggle/working/data/ITHackathon/train'):\n"
             "    os.symlink(DATA, '/kaggle/working/data/ITHackathon/train')\n"
             "print('DATA', DATA, len(os.listdir(DATA)))\n"
             "print(sorted(os.listdir(W)))\n"
             "WH = sorted(glob.glob('/kaggle/input/**/spyrrow-*.whl', recursive=True))  # E15: dataset wheel, cài offline\n"
             "if WH:\n"
             "    r = subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', '--no-index', '--find-links', os.path.dirname(WH[0]), 'spyrrow'], capture_output=True, text=True)\n"
             "    print('pip', r.returncode, r.stdout[-2000:], r.stderr[-2000:])\n"
             "    import importlib; importlib.invalidate_caches(); import spyrrow; print('spyrrow', spyrrow.__version__)\n"),
        cell("import platform, numpy, scipy, shapely\n"
             "print('nproc', os.cpu_count(), platform.processor())\n"
             "print(subprocess.run(['bash', '-lc', 'lscpu | head -20; free -g'], capture_output=True, text=True).stdout)\n"
             "print('numpy', numpy.__version__, 'scipy', scipy.__version__, 'shapely', shapely.__version__)\n"),
    ]
    for c in cmds:
        c = c.replace("DATA", data)
        cells.append(cell("t0 = time.time()\n"
                          f"r = subprocess.run({c!r}, shell=True, cwd=W, capture_output=True, text=True)\n"
                          "print(r.stdout[-20000:]); print(r.stderr[-5000:])\n"
                          "print('rc', r.returncode, 'elapsed', round(time.time() - t0, 1))\n"))
    cells.append(cell("subprocess.run('tar czf /kaggle/working/results.tgz -C /kaggle/working/nesting results exp_out 2>/dev/null; "
                      "rm -rf /kaggle/working/nesting /kaggle/working/data', shell=True)\n"
                      "print(os.listdir('/kaggle/working'))\n"))
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                       "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
    (out / "notebook.ipynb").write_text(json.dumps(nb, ensure_ascii=False), encoding="utf-8")
    meta = {"id": f"{owner}/{slug}", "title": slug, "code_file": "notebook.ipynb", "language": "python",
            "kernel_type": "notebook", "is_private": True, "enable_gpu": False, "enable_tpu": False,
            "enable_internet": False, "dataset_sources": [f"{owner}/{dataset}"] + ([f"{owner}/{wheels}"] if wheels else []), "competition_sources": [],
            "kernel_sources": [], "model_sources": []}
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    # kiểm nbformat + compile từng cell
    import nbformat
    nbformat.validate(nbformat.read(str(out / "notebook.ipynb"), as_version=4))
    for i, c in enumerate(cells):
        compile("".join(c["source"]), f"cell{i}", "exec")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--owner", required=True)
    ap.add_argument("--slug", required=True)
    ap.add_argument("--dataset", default="nest-train-data")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cmd", action="append", default=[])
    ap.add_argument("--cmd-file", default="")
    ap.add_argument("--wheels", default="", help="slug dataset chứa *.whl (vd nest-wheels), cài offline")
    a = ap.parse_args()
    cmds = a.cmd + ([x for x in Path(a.cmd_file).read_text(encoding="utf-8").splitlines() if x.strip()] if a.cmd_file else [])
    print(build(a.owner, a.slug, a.dataset, cmds, a.out, a.wheels))
