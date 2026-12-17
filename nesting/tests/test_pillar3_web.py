"""Bộ kiểm thử tự động Trụ cột 3 (Web Demo: bảo mật HTTP, framing, lifecycle, true cancel, strict check, offline demos)."""
import http.client
import json
import os
import pathlib
import socket
import sys
import threading
import time

import pytest

NEST = pathlib.Path(__file__).resolve().parent.parent
WEB = NEST / "web"
if str(NEST) not in sys.path:
    sys.path.insert(0, str(NEST))
if str(WEB) not in sys.path:
    sys.path.insert(0, str(WEB))

import server as web_server  # noqa: E402

os.environ["TAC_WEB_QUIET"] = "1"

SAMPLE_INP = {
    "L": 6000,
    "W": 1500,
    "pieces": [{"id": "C", "quantity": 1, "radius": 100}],
}
SAMPLE_OUT_1 = {"placements": [{"set_id": 1, "piece_id": "C", "center": [150.0, 150.0]}]}


def _start_srv(tmp_path, *, data_dir=None, demos_dir=None, worker_cmd=None):
    srv = web_server.create_server(
        "127.0.0.1", 0,
        data_dir=data_dir if data_dir is not None else (tmp_path / "missing_train"),
        demos_dir=demos_dir if demos_dir is not None else web_server.DEFAULT_DEMOS_DIR,
        worker_cmd=worker_cmd,
    )
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    th.start()
    return srv, th


def _req(port, method, path, body=None, headers=None, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    hdrs = {}
    if host is not None:
        hdrs["Host"] = host
    else:
        hdrs["Host"] = f"127.0.0.1:{port}"
    if body is not None and isinstance(body, (dict, list)):
        raw = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    elif isinstance(body, str):
        raw = body.encode("utf-8")
    elif isinstance(body, bytes):
        raw = body
    else:
        raw = None
    if headers:
        hdrs.update(headers)
    conn.request(method, path, body=raw, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    status = resp.status
    rh = dict(resp.getheaders())
    conn.close()
    return status, rh, data


def _raw_http(port, raw_bytes):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(raw_bytes)
        s.settimeout(3.0)
        chunks = []
        try:
            while True:
                c = s.recv(4096)
                if not c:
                    break
                chunks.append(c)
        except socket.timeout:
            pass
    return b"".join(chunks)


def test_security_headers_host_origin_and_framing(tmp_path):
    srv, th = _start_srv(tmp_path)
    p = srv.server_port
    try:
        # 1) Security headers & static whitelist
        st, hdrs, body = _req(p, "GET", "/")
        hl = {k.lower(): v for k, v in hdrs.items()}
        assert st == 200 and b"<!DOCTYPE html>" in body
        assert hl["x-content-type-options"] == "nosniff"
        assert hl["x-frame-options"] == "DENY"
        assert hl["referrer-policy"] == "no-referrer"
        assert "style-src 'self'" in hl["content-security-policy"]
        assert "script-src 'self'" in hl["content-security-policy"]
        assert "frame-ancestors 'none'" in hl["content-security-policy"]
        assert "'unsafe-inline'" not in hl["content-security-policy"]

        # HEAD /api/health
        st, hdrs, body = _req(p, "HEAD", "/api/health")
        assert st == 200 and body == b""
        assert {k.lower(): v for k, v in hdrs.items()}["cache-control"] == "no-store"

        # 2) Host spoofing / DNS rebinding (GET, HEAD, POST)
        for meth in ("GET", "HEAD"):
            st, _, _ = _req(p, meth, "/api/health", host=f"evil.com:{p}")
            assert st == 403
        st, _, _ = _req(p, "POST", "/api/validate", {"input": SAMPLE_INP}, host=f"evil.com:{p}")
        assert st == 403

        # Duplicate Host -> 400
        raw_dup_host = f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nHost: 127.0.0.1:{p}\r\n\r\n".encode()
        assert b"400 " in _raw_http(p, raw_dup_host)[:32]

        # 3) Bad Origin on POST -> 403; matching Origin -> 200
        st, _, _ = _req(p, "POST", "/api/validate", {"input": SAMPLE_INP}, headers={"Origin": "http://evil.com"})
        assert st == 403
        st, _, _ = _req(p, "POST", "/api/validate", {"input": SAMPLE_INP}, headers={"Origin": f"http://localhost:{p}"}, host=f"127.0.0.1:{p}")
        assert st == 403
        st, _, _ = _req(p, "POST", "/api/validate", {"input": SAMPLE_INP}, headers={"Origin": f"http://127.0.0.1:{p}"})
        assert st == 200

        # 4) Bad framing: negative Content-Length, non-digit, duplicate, Transfer-Encoding, oversized, wrong Content-Type, EOF
        for bad_hdr, exp_code in [
            (f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nContent-Length: -5\r\n\r\n", b"400 "),
            (f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nContent-Length: +5\r\n\r\n", b"400 "),
            (f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{{}}", b"400 "),
            (f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n", b"400 "),
            (f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nContent-Length: 99999999\r\n\r\n", b"413 "),
            (f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: text/plain\r\nContent-Length: 2\r\n\r\n{{}}", b"415 "),
        ]:
            resp = _raw_http(p, bad_hdr.encode())
            assert exp_code in resp[:32], (bad_hdr, resp[:64])

        # 5) NaN/Inf JSON rejected -> 400
        st, _, _ = _req(p, "POST", "/api/validate", '{"input":{"L":NaN}}', headers={"Content-Type": "application/json"})
        assert st == 400
        # Non-dict JSON -> 400
        st, _, _ = _req(p, "POST", "/api/validate", "[1,2,3]", headers={"Content-Type": "application/json"})
        assert st == 400

        # 6) Static whitelist blocks direct demo/traversal access (P0.5)
        for bad_path in (
            "/demo/set_000000.json",
            "/../server.py",
            "/api/demo/manifest.json",
            "/api/demo/..%2fserver.py",
            "/api/sample/../../README.md",
            "/api/sample/..%2f..%2fREADME.md",
        ):
            st, _, _ = _req(p, "GET", bad_path)
            assert st in (400, 404), (bad_path, st)
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_offline_startup_missing_train_and_all_3_demos_revalidated(tmp_path):
    srv, th = _start_srv(tmp_path, data_dir=tmp_path / "does_not_exist")
    p = srv.server_port
    try:
        st, _, data = _req(p, "GET", "/api/samples")
        assert st == 200 and json.loads(data)["samples"] == []

        st, _, data = _req(p, "GET", "/api/demos")
        assert st == 200
        demos = json.loads(data)["demos"]
        assert {d["id"] for d in demos} == {"slp_set_000045", "c1_vs_c31_set_000000", "qa_invalid_set_000000"}

        # Demo 1: E25 Trans-SLP set_000045 (22 -> 23) + hash khớp sau khi JS JSON.stringify lược `.0`!
        st, _, data = _req(p, "GET", "/api/demo/load/slp_set_000045")
        assert st == 200
        d1 = json.loads(data)
        assert d1["run_a"]["check"]["valid"] is True and d1["run_a"]["check"]["n_strict"] == 22
        assert d1["run_b"]["check"]["valid"] is True and d1["run_b"]["check"]["n_strict"] == 23
        # Mô phỏng JS lược `.0` (0.0 -> 0, -0.0 -> 0) và kiểm tra /api/validate trả đúng input_hash
        def _drop_dot_zero(o):
            if isinstance(o, float) and o.is_integer():
                return int(o)
            if isinstance(o, list):
                return [_drop_dot_zero(x) for x in o]
            if isinstance(o, dict):
                return {k: _drop_dot_zero(v) for k, v in o.items()}
            return o
        st_v, _, dv = _req(p, "POST", "/api/validate", {"input": _drop_dot_zero(d1["input"]), "mode": "competition_strict"})
        assert st_v == 200 and json.loads(dv)["input_hash"] == d1["input_hash"]

        # Demo 2: C1 vs C3.1 set_000000 (26 -> 29)
        st, _, data = _req(p, "GET", "/api/demo/load/c1_vs_c31_set_000000")
        assert st == 200
        d2 = json.loads(data)
        assert d2["run_a"]["check"]["n_strict"] == 26 and d2["run_b"]["check"]["n_strict"] == 29

        # Demo 3: QA invalid (n_raw=24, n_strict=0, error_count=4)
        st, _, data = _req(p, "GET", "/api/demo/load/qa_invalid_set_000000")
        assert st == 200
        d3 = json.loads(data)
        c3 = d3["run_a"]["check"]
        assert c3["valid"] is False and c3["verdict"] == "invalid"
        assert c3["n_strict"] == 0 and c3["raw"]["n_raw"] >= 20 and c3["error_count"] >= 3
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_strict_check_contract_eps_invalid_incomplete_and_semaphore(tmp_path):
    srv, th = _start_srv(tmp_path)
    p = srv.server_port
    try:
        # 1) competition_strict valid -> time_verified=False -> valid_unverified_time
        st, _, data = _req(p, "POST", "/api/check", {"input": SAMPLE_INP, "output": SAMPLE_OUT_1, "mode": "competition_strict"})
        assert st == 200
        c = json.loads(data)["check"]
        assert c["verdict"] == "valid_unverified_time" and c["valid"] is True and c["n_strict"] == 1 and c["time_verified"] is False

        # 2) research valid -> valid_research
        st, _, data = _req(p, "POST", "/api/check", {"input": SAMPLE_INP, "output": SAMPLE_OUT_1, "mode": "research"})
        assert st == 200 and json.loads(data)["check"]["verdict"] == "valid_research"

        # 3) Knife-edge EPS: 1.0 - 2e-6 (invalid) vs 1.0 + 2e-6 (valid)
        inp_r10 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]}
        out_bad = {"placements": [
            {"set_id": 1, "piece_id": "C", "center": [50.0, 50.0]},
            {"set_id": 2, "piece_id": "C", "center": [50.0 + 20.0 + 1.0 - 2e-6, 50.0]},
            {"set_id": 3, "piece_id": "C", "center": [500.0, 500.0]},  # clean set -> n_raw=1!
        ]}
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_r10, "output": out_bad, "mode": "competition_strict"})
        cb = json.loads(data)["check"]
        assert cb["verdict"] == "invalid" and cb["n_strict"] == 0 and cb["utilization_strict"] == 0.0
        assert cb["WA_strict"] == 6000.0 * 1500.0 and cb["raw"]["n_raw"] == 1 and cb["n"] == 0

        out_ok = {"placements": [
            {"set_id": 1, "piece_id": "C", "center": [50.0, 50.0]},
            {"set_id": 2, "piece_id": "C", "center": [50.0 + 20.0 + 1.0 + 2e-6, 50.0]},
        ]}
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_r10, "output": out_ok, "mode": "competition_strict"})
        co = json.loads(data)["check"]
        assert co["valid"] is True and co["n_strict"] == 2

        # 4) Incomplete (oversized placement count > 20,000)
        huge_out = {"placements": [{"set_id": i + 1, "piece_id": "C", "center": [10.0, 10.0]} for i in range(20001)]}
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_r10, "output": huge_out, "mode": "research"})
        assert st == 200
        ci = json.loads(data)["check"]
        assert ci["verdict"] == "incomplete" and ci["valid"] is False and ci["incomplete"] is True and ci["n_strict"] == 0

        # 5) Check semaphore limit -> 429 when both slots acquired
        srv.check_sem.acquire()
        srv.check_sem.acquire()
        try:
            st, _, _ = _req(p, "POST", "/api/check", {"input": SAMPLE_INP, "output": SAMPLE_OUT_1})
            assert st == 429
        finally:
            srv.check_sem.release()
            srv.check_sem.release()
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_fake_worker_lifecycle_events_ring_buffer_and_legacy_solve(tmp_path):
    fw = tmp_path / "fake_ok.py"
    fw.write_text(
        "import json, sys, time\n"
        "res_p = sys.argv[1]\n"
        "sys.stdin.buffer.read()\n"
        "# Phát > 260 sự kiện (vượt ring buffer 250) + 1 dòng quá dài không newline bị cắt\n"
        "for i in range(260):\n"
        "    ev = {'kind': 'frontier_updated', 'elapsed_s': round(i*0.001,3), 'engine': 'fake', 'n_best': 1 if i < 200 else 0, 'n_try': i+1, 'w_best_mm': 5900.0}\n"
        "    sys.stdout.buffer.write(b'EV ' + json.dumps(ev).encode() + b'\\n')\n"
        "sys.stdout.buffer.write(b'EV ' + b'x'*30000 + b'\\n')\n"
        "sys.stdout.buffer.write(b'EV {bad json}\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "open(res_p, 'w').write(json.dumps({'placements': [{'set_id': 1, 'piece_id': 'C', 'center': [150.0, 150.0]}]}))\n"
        "sys.stdout.buffer.write(b'DONE ' + json.dumps({'solver_seconds': 0.12, 'engine_used': 'fake:1'}).encode() + b'\\n')\n"
        "sys.stdout.buffer.flush()\n",
        encoding="utf-8",
    )
    srv, th = _start_srv(tmp_path, worker_cmd=[sys.executable, "-u", str(fw)])
    p = srv.server_port
    try:
        st, _, data = _req(p, "POST", "/api/jobs", {"input": SAMPLE_INP, "time": 5, "mode": "competition_strict"})
        assert st == 202
        jid = json.loads(data)["id"]
        for _ in range(100):
            st, _, data = _req(p, "GET", f"/api/jobs/{jid}?since=0&meta=1")
            snap = json.loads(data)
            if snap["status"] == "completed":
                break
            time.sleep(0.05)
        assert snap["status"] == "completed"
        assert snap["events_lost"] >= 10
        assert snap["latest"]["n_best"] == 1  # không giảm về 0 dù event 200..259 gửi n_best=0!
        assert snap["check"]["verdict"] == "valid_competition" and snap["check"]["time_verified"] is True

        # Backward-compatible /api/solve adapter (chấp nhận chuỗi số "30")
        st, _, data = _req(p, "POST", "/api/solve", {"input": SAMPLE_INP, "time": "30"})
        assert st == 200
        sres = json.loads(data)
        assert sres["check"]["n_strict"] == 1 and "output" in sres and "seconds" in sres
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_true_cancel_kills_silent_worker_and_grandchild_and_releases_slot(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    fw = tmp_path / "fake_hang.py"
    fw.write_text(
        "import subprocess, sys, time, json\n"
        "sys.stdin.buffer.read()\n"
        "gc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(gc.pid))\n"
        "sys.stdout.buffer.write(b'EV ' + json.dumps({'kind':'attempt_started','elapsed_s':0.01,'n_best':0}).encode() + b'\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    srv, th = _start_srv(tmp_path, worker_cmd=[sys.executable, "-u", str(fw)])
    p = srv.server_port
    try:
        st, _, data = _req(p, "POST", "/api/jobs", {"input": SAMPLE_INP, "time": 30})
        assert st == 202
        jid = json.loads(data)["id"]

        # Chờ grandchild spawn xong
        for _ in range(100):
            if pid_file.exists() and pid_file.read_text().strip().isdigit():
                break
            time.sleep(0.05)
        gc_pid = int(pid_file.read_text().strip())

        # Slot đang bận -> job thứ 2 phải bị 429 kèm active_job_id
        st2, _, d2 = _req(p, "POST", "/api/jobs", {"input": SAMPLE_INP, "time": 10})
        assert st2 == 429 and json.loads(d2)["active_job_id"] == jid

        # Cancel idempotent 2 lần
        st_c1, _, _ = _req(p, "POST", f"/api/jobs/{jid}/cancel", {})
        st_c2, _, _ = _req(p, "POST", f"/api/jobs/{jid}/cancel", {})
        assert st_c1 == 200 and st_c2 == 200

        snap = srv.jobs.wait_for(jid, timeout=8.0)
        assert snap is not None and snap["status"] == "cancelled"
        assert srv.jobs.active_job_id() is None

        # Xác nhận tiến trình cháu đã chết (Job Object trên Windows / killpg trên POSIX)
        time.sleep(0.2)
        if os.name == "nt":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, gc_pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if h:
                code = ctypes.c_uint32(0)
                ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
                ctypes.windll.kernel32.CloseHandle(h)
                assert code.value != 259, f"grandchild {gc_pid} vẫn còn sống (STILL_ACTIVE)!"
        else:
            with pytest.raises(ProcessLookupError):
                os.kill(gc_pid, 0)
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_watchdog_timeout_and_crash_release_slot(tmp_path):
    fw_hang = tmp_path / "silent_hang.py"
    fw_hang.write_text("import sys, time\nsys.stdin.buffer.read()\ntime.sleep(30)\n", encoding="utf-8")
    srv, th = _start_srv(tmp_path, worker_cmd=[sys.executable, "-u", str(fw_hang)])
    try:
        rec, busy = srv.jobs.submit(SAMPLE_INP, web_server._canonical_hash(SAMPLE_INP), "research", 5.0, None, "auto", watchdog_override_s=1.0)
        assert rec is not None and busy is None
        snap = srv.jobs.wait_for(rec.id, timeout=8.0)
        assert snap["status"] == "timed_out" and srv.jobs.active_job_id() is None
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)

    fw_crash = tmp_path / "crash.py"
    fw_crash.write_text("import sys\nsys.exit(7)\n", encoding="utf-8")
    srv2, th2 = _start_srv(tmp_path, worker_cmd=[sys.executable, "-u", str(fw_crash)])
    try:
        rec, _ = srv2.jobs.submit(SAMPLE_INP, web_server._canonical_hash(SAMPLE_INP), "research", 5.0, None, "auto")
        snap = srv2.jobs.wait_for(rec.id, timeout=8.0)
        assert snap["status"] == "failed" and srv2.jobs.active_job_id() is None
        assert "Traceback" not in (snap.get("error") or "")
    finally:
        srv2.shutdown()
        srv2.server_close()
        th2.join(timeout=2)


def test_real_job_worker_end_to_end_r750(tmp_path):
    srv, th = _start_srv(tmp_path)
    p = srv.server_port
    try:
        inp_750 = {"L": 6000, "W": 1500, "pieces": [{"id": "C750", "quantity": 1, "radius": 750}]}
        st, _, data = _req(p, "POST", "/api/jobs", {"input": inp_750, "time": 12, "mode": "competition_strict", "engine": "auto"})
        assert st == 202
        jid = json.loads(data)["id"]
        snap = srv.jobs.wait_for(jid, timeout=20.0)
        assert snap["status"] == "completed", snap
        assert snap["check"]["verdict"] == "valid_competition"
        assert snap["check"]["n_strict"] == 3
        assert snap["check"]["engine_used"] == "geometric:homogeneous_circles"
        assert len(snap["output"]["placements"]) == 3

        # Kiểm tra chạy live 10s trực tiếp trên chính demo set_000045 (neo ngân sách sau import, khớp hash!)
        st_d, _, dd = _req(p, "GET", "/api/demo/load/slp_set_000045")
        assert st_d == 200
        demo45 = json.loads(dd)
        st_j, _, dj = _req(p, "POST", "/api/jobs", {
            "input": demo45["input"], "time": 10, "mode": "competition_strict", "engine": "auto",
        })
        assert st_j == 202
        j45 = json.loads(dj)
        assert j45["input_hash"] == demo45["input_hash"]
        snap45 = srv.jobs.wait_for(j45["id"], timeout=30.0)
        assert snap45["status"] == "completed", snap45
        assert snap45["check"]["valid"] is True and snap45["check"]["error_count"] == 0
        if srv.spyrrow_ok:
            assert snap45["check"]["verdict"] == "valid_competition"
            assert snap45["check"]["n_strict"] >= 1
        else:
            assert snap45["check"]["verdict"] in ("valid_competition", "empty")
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_r1_audit_h1_amplification_and_h2_bounded_check(tmp_path, monkeypatch):
    srv, th = _start_srv(tmp_path)
    p = srv.server_port
    try:
        inp_r10 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]}
        # H1a: siêu dài set_id bị chặn, không khuếch đại response
        bad_pls = [{"set_id": "A" * 50_000, "piece_id": "C", "center": [50.0, 50.0]}] + [
            {"set_id": i + 2, "piece_id": "C", "center": [50.0, 50.0]} for i in range(200)
        ]
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_r10, "output": {"placements": bad_pls}, "mode": "research"})
        assert st == 200 and len(data) < 4096
        c = json.loads(data)["check"]
        assert c["incomplete"] is True and c["valid"] is False and c["n_strict"] == 0

        # H1b: set_id dạng list bị chặn
        st, _, data = _req(p, "POST", "/api/check", {
            "input": inp_r10,
            "output": {"placements": [{"set_id": ["x"], "piece_id": "C", "center": [50.0, 50.0]}]},
            "mode": "research",
        })
        assert st == 200 and json.loads(data)["check"]["incomplete"] is True

        # H1c: normalize_check cắt gọn violations/set_ids/bad_sets
        nc = web_server.normalize_check({
            "valid": False, "n_strict": 0, "n_raw": 0, "set_area": 1.0, "upper_bound": 10,
            "errors": ["E" * 5000],
            "bad_sets": ["B" * 5000],
            "violations": [{"kind": "gap", "set_ids": ["S" * 5000], "piece_ids": ["P" * 5000], "message": "M" * 5000}],
        }, inp_r10, "research", "h")
        assert len(nc["errors"][0]) <= 240
        assert len(nc["bad_sets"][0]) <= 64
        assert len(nc["diagnostics"]["violations"][0]["message"]) <= 240
        assert len(nc["diagnostics"]["violations"][0]["set_ids"][0]) <= 64

        # H2a: real --check-worker chạy end-to-end khi n_pl > INPROC_CHECK_MAX_PL (260 hình tròn r=5 cách nhau đều)
        inp_r5 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 5}]}
        grid_pls = [
            {"set_id": i + 1, "piece_id": "C", "center": [20.0 + (i % 100) * 20.0, 20.0 + (i // 100) * 20.0]}
            for i in range(260)
        ]
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_r5, "output": {"placements": grid_pls}, "mode": "competition_strict"})
        assert st == 200
        cg = json.loads(data)["check"]
        assert cg["valid"] is True and cg["n_strict"] == 260 and cg["incomplete"] is False

        # H2b: worker kiểm định bị treo sẽ bị ngắt đúng hạn và trả incomplete=True, nhả check_sem
        slow_w = tmp_path / "slow_chk.py"
        slow_w.write_text("import sys, time\nsys.stdin.buffer.read()\ntime.sleep(30)\n", encoding="utf-8")
        monkeypatch.setattr(web_server, "DEFAULT_WORKER_PY", slow_w)
        monkeypatch.setattr(web_server, "CHECK_TIMEOUT_S", 0.3)
        t0 = time.monotonic()
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_r5, "output": {"placements": grid_pls}, "mode": "research"})
        dt = time.monotonic() - t0
        assert st == 200 and dt < 6.0
        ct = json.loads(data)["check"]
        assert ct["incomplete"] is True and ct["valid"] is False and ct["n_strict"] == 0
        assert srv.check_sem.acquire(timeout=2.0)
        assert srv.check_sem.acquire(timeout=2.0)
        srv.check_sem.release()
        srv.check_sem.release()
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_r1_audit_h3_keepalive_smuggling_and_l2_l7_http(tmp_path):
    srv, th = _start_srv(tmp_path)
    p = srv.server_port
    try:
        smuggled = f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\n\r\n".encode("ascii")
        probes = [
            f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Length: {len(smuggled)}\r\n\r\n".encode() + smuggled,
            f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nTransfer-Encoding: chunked\r\n\r\n".encode() + smuggled,
            f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Length: 0\r\nContent-Length: 0\r\n\r\n".encode() + smuggled,
            f"POST /api/nope HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Length: {len(smuggled)}\r\n\r\n".encode() + smuggled,
            f"POST /api/jobs/bad!id/cancel HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Length: {len(smuggled)}\r\n\r\n".encode() + smuggled,
            f"PUT /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Length: {len(smuggled)}\r\n\r\n".encode() + smuggled,
        ]
        for raw_req in probes:
            resp = _raw_http(p, raw_req)
            assert resp.count(b"HTTP/1.1 ") == 1, f"smuggling detected: {resp[:200]!r}"
            assert b"200 OK" not in resp[:40]
            assert b"connection: close" in resp.lower(), resp[:200]

        # L7: PUT trả 501 JSON kèm security headers
        put_resp = _raw_http(p, f"PUT /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\n\r\n".encode())
        head, _, body = put_resp.partition(b"\r\n\r\n")
        assert b"501 " in head.splitlines()[0]
        assert b"content-security-policy:" in head.lower()
        assert b"x-content-type-options: nosniff" in head.lower()
        assert b"x-frame-options: deny" in head.lower()
        assert isinstance(json.loads(body.decode("utf-8")), dict)

        # L2: HEAD với Host sai trả 403 và body rỗng tuyệt đối
        head_resp = _raw_http(p, b"HEAD /api/health HTTP/1.1\r\nHost: evil.com:9999\r\n\r\n")
        hh, _, hb = head_resp.partition(b"\r\n\r\n")
        assert b"403 " in hh.splitlines()[0]
        assert hb == b"", f"HEAD returned body: {hb!r}"
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def test_r1_audit_m1_to_m7_and_l1_l3_l4_l7(tmp_path):
    fw = tmp_path / "fake_audit.py"
    fw.write_text(
        "import json, sys\n"
        "res_p = sys.argv[1]\n"
        "raw = sys.stdin.buffer.read(6_000_001)\n"
        "if len(raw) > 6_000_000:\n"
        "    sys.exit(9)\n"
        "sys.stdout.buffer.write(b'EV {\"kind\":\"bad_num\",\"elapsed_s\":1e309}\\n')\n"
        "for i in range(260):\n"
        "    ev = {'kind': 'tick', 'elapsed_s': 0.01, 'engine': 'fake', 'n_best': 1}\n"
        "    sys.stdout.buffer.write(b'EV ' + json.dumps(ev).encode() + b'\\n')\n"
        "sys.stdout.buffer.flush()\n"
        "open(res_p, 'w').write(json.dumps({'placements': [{'set_id': 1, 'piece_id': 'C', 'center': [150.0, 150.0]}]}))\n"
        "sys.stdout.buffer.write(b'DONE ' + json.dumps({'solver_seconds': 0.05, 'engine_used': 'fake:1'}).encode() + b'\\n')\n"
        "sys.stdout.buffer.flush()\n",
        encoding="utf-8",
    )
    srv, th = _start_srv(tmp_path, worker_cmd=[sys.executable, "-u", str(fw)])
    p = srv.server_port
    try:
        # M1: Content-Length 5000 chữ số -> 413
        big_cl = "9" * 5000
        resp = _raw_http(p, f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nContent-Length: {big_cl}\r\n\r\n".encode())
        assert b"413 " in resp[:32]

        # M2: 1e309 trong JSON -> 400
        st, _, _ = _req(p, "POST", "/api/validate", '{"input":{"L":1e309,"W":1500,"pieces":[]}}', headers={"Content-Type": "application/json"})
        assert st == 400

        # M3: JSON lồng 600 tầng -> 400 (không 500)
        deep = '{"a":' * 600 + '1' + '}' * 600
        st, _, _ = _req(p, "POST", "/api/validate", deep, headers={"Content-Type": "application/json"})
        assert st == 400

        # L1: /api/solve với time = 10**400 -> 400 (không 500)
        st, _, _ = _req(p, "POST", "/api/solve", {"input": SAMPLE_INP, "time": 10**400})
        assert st == 400

        # M5: 2.2 MB UTF-8 non-ASCII trong input (nếu ensure_ascii=True sẽ phình lên 6.6 MB > 6 MB và chết mã 9)
        utf8_inp = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 100}], "note": "à" * 1_100_000}
        raw_utf8 = json.dumps({"input": utf8_inp, "time": 5, "mode": "research"}, ensure_ascii=False).encode("utf-8")
        assert 2_000_000 < len(raw_utf8) < 3_000_000
        st, _, data = _req(p, "POST", "/api/jobs", raw_utf8, headers={"Content-Type": "application/json"})
        assert st == 202, data
        jid = json.loads(data)["id"]
        snap_done = srv.jobs.wait_for(jid, timeout=10.0)
        assert snap_done["status"] == "completed", snap_done

        # M1 (?since= 5000 chữ số -> 200) & L3 (events_lost không cộng dồn)
        st, _, d0 = _req(p, "GET", f"/api/jobs/{jid}?since=0&meta=1")
        assert st == 200 and json.loads(d0)["events_lost"] == 10
        st, _, d1 = _req(p, "GET", f"/api/jobs/{jid}?since=1&meta=1")
        assert st == 200 and json.loads(d1)["events_lost"] == 9
        st, _, d5 = _req(p, "GET", f"/api/jobs/{jid}?since=5&meta=1")
        assert st == 200 and json.loads(d5)["events_lost"] == 5
        st, _, d10 = _req(p, "GET", f"/api/jobs/{jid}?since=10&meta=1")
        assert st == 200 and json.loads(d10)["events_lost"] == 0
        st, _, dbig = _req(p, "GET", f"/api/jobs/{jid}?since={'9'*5000}&meta=1")
        assert st == 200 and json.loads(dbig)["events_lost"] == 10

        # M7: valid_over_time khi time_verified=True và wall_seconds > 120
        nc_ot = web_server.normalize_check(
            {"valid": True, "n_strict": 1, "n_raw": 1, "set_area": 100.0, "WA_strict": 100.0, "utilization_strict": 0.5, "upper_bound": 10, "errors": []},
            SAMPLE_INP, "competition_strict", "h", time_verified=True, wall_seconds=121.5,
        )
        assert nc_ot["verdict"] == "valid_over_time" and nc_ot["within_120s"] is False

        # L4: _sanitize_msg ẩn đường dẫn Windows có dấu cách
        san = web_server._sanitize_msg(r"err in J:\vi\AI_Competition\IT Hackathon\repo\nesting\server.py:12")
        assert "IT Hackathon" not in san and "<path>" in san

        # L7: engine="sparrow" bị từ chối khi spyrrow_ok=False
        srv.spyrrow_ok = False
        st, _, _ = _req(p, "POST", "/api/jobs", {"input": SAMPLE_INP, "time": 5, "engine": "sparrow"})
        assert st == 400

        # L7: manifest.json làm tròn 5999,636 mm
        st, _, dm = _req(p, "GET", "/api/demos")
        assert st == 200
        d45 = next(d for d in json.loads(dm)["demos"] if d["id"] == "slp_set_000045")
        assert "5999,636" in d45["subtitle"] and "5999,635" not in d45["subtitle"]
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)


def _make_comb(n_teeth, w=400.0, h=400.0):
    pts = [(0.0, 0.0), (w, 0.0)]
    step = w / (2 * n_teeth)
    for i in range(n_teeth - 1, -1, -1):
        x_r = (2 * i + 2) * step
        x_l = (2 * i + 1) * step
        pts.append((x_r, h))
        pts.append((x_l, h))
        if i > 0:
            pts.append((x_l, h * 0.1))
            pts.append((2 * i * step, h * 0.1))
    pts.append((0.0, h))
    return [[round(x, 3), round(y, 3)] for x, y in pts]


def test_r2_audit_comb_dos_surrogates_slowloris_headers_and_m2(tmp_path, monkeypatch):
    srv, th = _start_srv(tmp_path)
    p = srv.server_port
    try:
        # R2-H2: lone UTF-16 surrogate bị từ chối 400 (không 500, không đầu độc GET /api/jobs)
        for ep, payload in [
            ("/api/validate", '{"input":{"L":6000,"W":1500,"pieces":[{"id":"\\uD800","quantity":0,"radius":10}]}}'),
            ("/api/validate", '{"input":{"L":6000,"W":1500,"pieces":[{"id":"C","quantity":1,"radius":10}],"\\uD800":1}}'),
            ("/api/jobs", '{"input":{"L":6000,"W":1500,"pieces":[{"id":"C","quantity":1,"radius":10}]},"name":"\\uD800","time":5}'),
        ]:
            st, _, _ = _req(p, "POST", ep, payload, headers={"Content-Type": "application/json"})
            assert st == 400, (ep, st)
        st, _, dj = _req(p, "GET", "/api/jobs")
        assert st == 200 and json.loads(dj)["active_job_id"] is None

        # Valid surrogate pair (emoji U+1F600) vẫn qua được
        st, _, _ = _req(p, "POST", "/api/validate", '{"input":{"L":6000,"W":1500,"pieces":[{"id":"C","quantity":1,"radius":10}]},"note":"\\uD83D\\uDE00"}', headers={"Content-Type": "application/json"})
        assert st == 200

        # R2-M2a: set_id số nguyên > 64-bit bị chặn (không khuếch đại 174x)
        inp_r10 = {"L": 6000, "W": 1500, "pieces": [{"id": "C", "quantity": 1, "radius": 10}]}
        st, _, data = _req(p, "POST", "/api/check", {
            "input": inp_r10,
            "output": {"placements": [{"set_id": 10**100, "piece_id": "C", "center": [50.0, 50.0]}]},
            "mode": "research",
        })
        assert st == 200 and json.loads(data)["check"]["incomplete"] is True

        # R2-M2b: main_check cắt gọn errors nhưng giữ nguyên error_count (> 200) -> verdict="invalid" (không bị biến thành incomplete)
        many_bad = [{"set_id": "S" * 200 + str(i), "piece_id": "C", "center": [50.0, 50.0]} for i in range(400)]
        st, _, data = _req(p, "POST", "/api/check", {
            "input": inp_r10, "output": {"placements": many_bad}, "mode": "research",
        })
        assert st == 200
        cm = json.loads(data)["check"]
        assert cm["verdict"] == "invalid" and cm["incomplete"] is False and cm["error_count"] >= 400 and len(cm["errors"]) <= 200

        # R2-L2: normalize_check lọc p1/p2/indices/bad_sets dị dạng
        nc = web_server.normalize_check({
            "valid": False, "n_strict": 0, "n_raw": 0, "set_area": 1.0, "upper_bound": 10,
            "errors": [], "bad_sets": 123,
            "violations": [{"kind": "gap", "indices": 123, "p1": ["x" * 10000], "p2": [1, 2, 3]}],
        }, inp_r10, "research", "h")
        assert nc["bad_sets"] == []
        assert nc["diagnostics"]["violations"][0]["p1"] is None
        assert nc["diagnostics"]["violations"][0]["indices"] == []

        # R2-M3: khoảng trắng trước `:` trong tên header & \x0b OWS đều bị chặn 400 + close (0 smuggling)
        smuggled = f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\n\r\n".encode("ascii")
        for hdr_line in (
            f"Content-Length : {len(smuggled)}",
            "Transfer-Encoding : chunked",
            f"Content-Length\t: {len(smuggled)}",
            "Content-Length: \x0b0",
        ):
            raw = f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\n{hdr_line}\r\n\r\n".encode("latin1") + smuggled
            resp = _raw_http(p, raw)
            assert resp.count(b"HTTP/1.1 ") == 1 and b"400 " in resp[:32] and b"connection: close" in resp.lower(), (hdr_line, resp[:160])

        # R2-L5: GARBAGE request line trả đủ HTTP/1.1 400 + headers; Expect: 100-continue với Origin xấu không phát 100
        g_resp = _raw_http(p, b"GARBAGE\r\n")
        assert g_resp.startswith(b"HTTP/1.1 400 ") and b"content-security-policy:" in g_resp.lower()
        exp_resp = _raw_http(p, f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nOrigin: http://evil.com\r\nExpect: 100-continue\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n".encode())
        assert b"100 Continue" not in exp_resp and b"403 " in exp_resp[:32]

        # R2-M1: slowloris nhỏ giọt 1 byte / 0.12s bị ngắt bởi MAX_BODY_READ_S (nhờ read1)
        import select
        monkeypatch.setattr(web_server, "SOCKET_TIMEOUT_S", 0.4)
        monkeypatch.setattr(web_server, "MAX_BODY_READ_S", 0.45)
        t0 = time.monotonic()
        sl_resp = b""
        with socket.create_connection(("127.0.0.1", p), timeout=3) as s:
            s.sendall(f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: application/json\r\nContent-Length: 20\r\n\r\n".encode())
            s.settimeout(1.0)
            for _ in range(20):
                rdy, _, _ = select.select([s], [], [], 0.0)
                if rdy:
                    break
                try:
                    s.sendall(b"{")
                except OSError:
                    break
                rdy, _, _ = select.select([s], [], [], 0.12)
                if rdy:
                    break
            try:
                while True:
                    c = s.recv(4096)
                    if not c:
                        break
                    sl_resp += c
            except OSError:
                pass
        assert time.monotonic() - t0 < 1.5
        assert b"408 " in sl_resp[:32], sl_resp[:120]

        # R2-H1: 2 đa giác lược (2x400 = 800 đỉnh > INPROC_CHECK_MAX_VERTS=128) đi qua --check-worker và bị ngắt đúng hạn
        comb = _make_comb(100)
        assert len(comb) > 128
        comb_rot = [[y, 400.0 - x] for x, y in comb]
        inp_comb = {"L": 6000, "W": 1500, "pieces": [{"id": "K", "quantity": 1, "vertices": comb}]}
        out_comb = {"placements": [
            {"set_id": 1, "piece_id": "K", "vertices": [[x + 100, y + 100] for x, y in comb]},
            {"set_id": 2, "piece_id": "K", "vertices": [[x + 100, y + 100] for x, y in comb_rot]},
        ]}
        monkeypatch.setattr(web_server, "CHECK_TIMEOUT_S", 0.35)
        monkeypatch.setattr(web_server, "SOCKET_TIMEOUT_S", 10.0)
        monkeypatch.setattr(web_server, "MAX_BODY_READ_S", 20.0)
        t0 = time.monotonic()
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_comb, "output": out_comb, "mode": "research"})
        assert st == 200 and time.monotonic() - t0 < 5.0
        cc = json.loads(data)["check"]
        assert cc["valid"] is False and cc["n_strict"] == 0

        # R2-L1: mock worker ghi chk.json hỏng -> trả incomplete=True (không 500)
        bad_w = tmp_path / "bad_chk.py"
        bad_w.write_text("import sys\nopen(sys.argv[2], 'w').write('{not json')\n", encoding="utf-8")
        monkeypatch.setattr(web_server, "DEFAULT_WORKER_PY", bad_w)
        monkeypatch.setattr(web_server, "CHECK_TIMEOUT_S", 5.0)
        st, _, data = _req(p, "POST", "/api/check", {"input": inp_comb, "output": out_comb, "mode": "research"})
        assert st == 200 and json.loads(data)["check"]["incomplete"] is True

        # R2-L6: _sanitize_msg ẩn cả đường dẫn `/` và UNC `\\server\share`
        assert "secret" not in web_server._sanitize_msg(r"fail \\filesrv\secret\a.json")
        assert "IT Hackathon" not in web_server._sanitize_msg("fail J:/vi/IT Hackathon/a.py:9")
        # R3-L2: đường dẫn mở rộng Windows `\\?\C:\...`
        assert "secret" not in web_server._sanitize_msg(r"fail \\?\C:\Users\HP\secret.json")

        # R3-H1: `_canonical_hash` chặn phình `1e308` (309 chữ số) và bỏ qua khóa rác khổng lồ
        big_inp = dict(SAMPLE_INP, pad=[1e308] * 200_000)
        t0 = time.monotonic()
        h1 = web_server._canonical_hash(big_inp)
        dt = time.monotonic() - t0
        assert h1 == web_server._canonical_hash(SAMPLE_INP)
        assert dt < 0.5, f"_canonical_hash chậm bất thường: {dt:.3f}s"
        assert isinstance(web_server._norm_nums(1e308), float)
        assert web_server._norm_nums(-0.0) == 0 and isinstance(web_server._norm_nums(0.0), int)

        # R3-M1: obs-fold, bare \r, From unixfrom, non-OWS \x0b/\x0c trên Host/Origin/Content-Type
        for raw in (
            f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nX-A: 1\r\n 2\r\n\r\n".encode("latin1") + smuggled,
            f"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nX-A: 1\rContent-Length: 49\r\n\r\n".encode("latin1") + smuggled,
            f"GET /api/health HTTP/1.1\r\nFrom nobody Thu Jan  1 00:00:00 1970\r\nHost: 127.0.0.1:{p}\r\n\r\n".encode("latin1") + smuggled,
            f"GET /api/health HTTP/1.1\r\nHost: \x0b127.0.0.1:{p}\r\n\r\n".encode("latin1") + smuggled,
            f"POST /api/validate HTTP/1.1\r\nHost: 127.0.0.1:{p}\r\nContent-Type: \x0bapplication/json\r\nContent-Length: 2\r\n\r\n{{}}".encode("latin1"),
        ):
            r_raw = _raw_http(p, raw)
            assert r_raw.count(b"HTTP/1.1 ") == 1 and b"200 OK" not in r_raw[:32] and b"connection: close" in r_raw.lower(), r_raw[:200]

        # R3-L1: HTTP/0.9 trả đủ HTTP/1.1 status line + CSP và không treo chờ dòng trống thứ hai
        for raw09 in (b"GET /api/health\r\n", b"GET /api/health HTTP/0.9\r\n\r\n"):
            r09 = _raw_http(p, raw09)
            assert r09.startswith(b"HTTP/1.1 ") and b"content-security-policy:" in r09.lower() and b"connection: close" in r09.lower(), r09[:160]
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2)
