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

## Việc đang chờ / hành động kế tiếp (cập nhật 14/12 ~20:30)
Đã xong thêm: A04 (hao ở pha tìm kiếm, raster res 4 phình mảnh 9–14%), E03b/E04/E06/E07b/E10 (REJECT), E05 (res 2 chỉ +3 ⇒ bỏ),
E07 (`run_inc` = nén chính xác từng mảnh khi đặt: legacy20 1 tiến trình 335 → 339).
Đang chạy trên Kaggle CPU (notebook private, xem `benchmarks/kaggle/build_kernel.py`; tài khoản nguyenminhtric, khiemvn — KHÔNG dùng barakuga):
1. **E08** dev60 @100 s, A mặc định vs B `{"inc": true}` (2 kernel `nest-e08-inc-dev60-h1/h2`). Quyết định bật `inc` mặc định dựa trên đây.
2. **E09** dev60 @100 s, A `inc` vs B `inc + greedy_frac 1.0` (khiemvn `nest-e09-gfrac-dev60-h1/h2`).
3. **E11** legacy20 @100 s, 1 tiến trình: `inc` vs `inc + ruin&recreate đuôi` (`nest-e11-ruin-recreate`).
Lấy kết quả: `KAGGLE_CONFIG_DIR=J:/.kaggle/account_<x> kaggle kernels output <owner>/<slug> -p <dir>` rồi giải nén `results.tgz`;
so sánh: `python benchmarks/compare_runs.py <runA> <runB>`.
Sau cùng: xác nhận cấu hình chốt trên **holdout150** (chưa đụng) trước khi đổi mặc định — chống overfit dev60.

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- Repo GitHub đã public (14/12), trùng B0. Chưa push lịch sử P0 — chờ user quyết định.
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
