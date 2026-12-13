"""Web demo cho solver xếp rập.  python web/server.py  rồi mở http://localhost:8000"""
import json
import os
import sys
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from checker import check  # noqa: E402
from solver import solve  # noqa: E402

DATA = Path(os.environ.get("NEST_DATA", ROOT.parent.parent / "data" / "ITHackathon" / "train"))
MAX_BODY = 5 * 1024 * 1024


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT / "static"), **kw)

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/samples":
            files = sorted(p.name for p in DATA.glob("*.json"))[:1000] if DATA.exists() else []
            return self._json({"samples": files})
        if self.path.startswith("/api/sample/"):
            name = os.path.basename(self.path[len("/api/sample/"):])
            p = DATA / name
            if not p.is_file():
                return self._json({"error": "không tìm thấy file"}, 404)
            return self._json(json.loads(p.read_text(encoding="utf-8")))
        return super().do_GET()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        if n > MAX_BODY:
            return self._json({"error": "file quá lớn"}, 413)
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return self._json({"error": "JSON không hợp lệ"}, 400)
        try:
            if self.path == "/api/solve":
                inp = req["input"]
                t = float(min(max(req.get("time", 30), 30), 110))
                t0 = time.time()
                out = solve(inp, t)
                el = time.time() - t0
                res = check(inp, out)
                return self._json({"output": out, "check": res, "seconds": el})
            if self.path == "/api/check":
                return self._json({"check": check(req["input"], req["output"])})
        except Exception as e:  # trả lỗi rõ ràng cho giao diện
            return self._json({"error": f"{type(e).__name__}: {e}"}, 400)
        return self._json({"error": "không có endpoint"}, 404)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Mở http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
