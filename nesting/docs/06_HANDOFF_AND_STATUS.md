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

## Việc đang chờ / 3 hành động kế tiếp
1. **E01-profile** (≤ 15 phút, legacy20 3 file): đo thời gian theo giai đoạn (Orientation, FFT window, full scan, compact, raster, validate)
   và RSS từng tiến trình → xác định nút thắt trước khi chọn hướng tối ưu.
2. **E00d — XONG**: dev60 B0-fixed n=940, WA_strict 160.107.174,9955; 1 ca vượt 5,7 s do nghi áp lực RAM (xem Decision Log).
3. **E01/E02 smoke trên legacy20** (mỗi cấu hình ~20 phút): res 3 vs 4 cố định; `n_extra` 4/8 góc. Chỉ đưa cấu hình không tệ hơn lên dev60.

Việc khác đã ghi: fast path mảnh nhỏ (P2), sửa XSS web (P3), đọc toàn văn R3/R4/R5 (nâng mức bằng chứng).

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- ~~Quyền đọc repo GitHub~~ — user xác nhận 14/12: ZIP là bản mới nhất.
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
