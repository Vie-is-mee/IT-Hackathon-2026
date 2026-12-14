# 06 — Handoff & status

**Cập nhật:** 14/12/2026 · **Stage hiện tại:** 1 (P0) · **Người làm phiên này:** Claude Code (Opus 5.5) theo chỉ thị `CLAUDE_CODE_MASTER_PROMPT_IT_HACKATHON_2026.md`.

## Vị trí làm việc
- Thư mục: `J:\vi\AI_Competition\IT Hackathon\`
  - `repo/` — git cục bộ từ ZIP; tag `B0` = nguyên trạng; nhánh `dev/p0` = bản P0. **Chưa push** (repo GitHub private, tài khoản gh trên máy không vào được).
  - `wt_b0/` — git worktree ở tag B0 (dùng làm challenger khi benchmark).
  - `official_site/` — bản tải trang BTC (bundle JS) để đối chiếu checker.
  - `runs_tmp/` — log stdout của các batch.

## Bản tốt nhất đã kiểm
- **B0** (tag `B0`): baseline gốc. Hợp lệ trên legacy20 nhưng có lỗi an toàn với hình tròn + không có cận thời gian cứng.
- **B0-fixed** (`dev/p0`): **bản hiện hành**, đã qua gate P0. legacy20 @60 s, 4 worker, laptop: 20/20 hợp lệ, tổng n 341,
  tổng WA_strict 52.635.085,01 mm², wall max 57,5 s (B0: n 339, wall max 76,8 s). Chi tiết: `05_DECISION_LOG.md` E00a–c.

## Tái lập
```bash
cd repo/nesting
python -m pytest -m "not slow"     # nhanh
python -m pytest                   # đủ (gồm subprocess)
python benchmarks/run_bench.py --run-id <ID> --inputs legacy20 --time 60 --workers 4                 # bản dev/p0
python benchmarks/run_bench.py --run-id <ID> --solver-dir ../../wt_b0/nesting --inputs legacy20 --time 60 --workers 4   # B0
```

## Việc đang chờ / hành động kế tiếp (cập nhật 14/12 ~22:05)
Kết luận chính đến giờ (chi tiết `05_DECISION_LOG.md`):
- **E08 KEEP `inc`**: dev60 @100 s, 947 → 969 (+22, thắng 22 / thua 0, p < 1e-4), 60/60 hợp lệ.
- E11 (prototype) ruin & recreate đuôi: +3 legacy20; đã tích hợp (`rr`, cần `inc`) — E12 đang đo trên dev60.
- E12-fix: `run_inc` O(n²) với rất nhiều mảnh (synth tiny n = 0, 113 s) ⇒ đã sửa, parity trùng; 128/128 test pass.
- REJECT: E03b, E04 (OMP raster), E06 (NFP Python), E07b (CA), E09 (greedy_frac 1), E10 (raster sát); E05 res 2 không đáng.
Đang chạy (Kaggle CPU, notebook private):
1. **E12** dev60: `inc` vs `inc+rr` (nguyenminhtric `nest-e12-rr-dev60-h1/h2`).
2. **E13 holdout150** (dùng 1 lần để chốt): A mặc định hiện hành vs B `{"inc": true, "rr": true}` (khiemvn `nest-e13-holdout-p1..p3`,
   nguyenminhtric `p4, p5`; mỗi kernel 30 ca, ghép cặp AB/BA).
Khi xong: gộp `records.jsonl` các phần (`results/runs/E13_*`), `python benchmarks/compare_runs.py` ⇒ nếu B thắng có ý nghĩa và
không có ca không hợp lệ / timeout ⇒ **đổi mặc định** (`random_config`/`_rand_cfg` qua CFG_OVERRIDE mặc định `inc`, `rr`), chạy lại
toàn bộ test, cập nhật README/AI_DISCLOSURE. Nếu E12 cho `rr` trung tính ⇒ cân nhắc chỉ bật `inc`.
Ý tưởng kế (chưa làm): ruin theo vùng giữa tấm (không chỉ đuôi); tỉ lệ greedy/R&R; res 3 dưới `inc`.

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- Repo GitHub đã public (14/12), trùng B0. Chưa push lịch sử P0 — chờ user quyết định.
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
