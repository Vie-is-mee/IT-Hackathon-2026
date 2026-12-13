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
- **B0-fixed** (`dev/p0`): xem Decision Log mục E00/P0-03 cho số liệu và trạng thái gate.

## Tái lập
```bash
cd repo/nesting
python -m pytest -m "not slow"     # nhanh
python -m pytest                   # đủ (gồm subprocess)
python benchmarks/run_bench.py --run-id <ID> --inputs legacy20 --time 60 --workers 4                 # bản dev/p0
python benchmarks/run_bench.py --run-id <ID> --solver-dir ../../wt_b0/nesting --inputs legacy20 --time 60 --workers 4   # B0
```

## Việc đang chờ / 3 hành động kế tiếp
(xem cuối file — cập nhật mỗi phiên)

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- Quyền đọc repo GitHub (hoặc xác nhận ZIP là bản mới nhất).
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
