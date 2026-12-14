# 06 — Handoff & status

> **Agent mới: đọc `07_AGENT_HANDOFF_FULL.md` trước** (đầy đủ ngữ cảnh, job đang chạy, việc tiếp theo).

**Cập nhật:** 14/12/2026 · **Stage hiện tại:** 1 (P0) · **Người làm phiên này:** Claude Code (Opus 5.5) theo chỉ thị `CLAUDE_CODE_MASTER_PROMPT_IT_HACKATHON_2026.md`.

## Vị trí làm việc
- Thư mục: `J:\vi\AI_Competition\IT Hackathon\`
  - `repo/` — git cục bộ từ ZIP; tag `B0` = nguyên trạng; nhánh `dev/p0` = bản P0. **Chưa push** (repo GitHub private, tài khoản gh trên máy không vào được).
  - `wt_b0/` — git worktree ở tag B0 (dùng làm challenger khi benchmark).
  - `official_site/` — bản tải trang BTC (bundle JS) để đối chiếu checker.
  - `runs_tmp/` — log stdout của các batch.

## Bản tốt nhất đã kiểm
- **C1** (tag cục bộ `C1`, nhánh `dev/p0`, 14/12): mặc định `inc + rr`. Holdout150 @100 s Kaggle: n 2.585 vs 2.511 của B0-fixed
  (+74, 70/0), 150/150 hợp lệ, wall max 98 s. dev60: 971 vs 947.
- **B0-fixed** (rollback: `--override '{"inc": false, "rr": false}'` hoặc commit trước C1). **B0**: tag `B0`.

## Tái lập
```bash
cd repo/nesting
python -m pytest -m "not slow"     # nhanh
python -m pytest                   # đủ (gồm subprocess)
python benchmarks/run_bench.py --run-id <ID> --inputs legacy20 --time 60 --workers 4                 # bản dev/p0
python benchmarks/run_bench.py --run-id <ID> --solver-dir ../../wt_b0/nesting --inputs legacy20 --time 60 --workers 4   # B0
```

## Việc đang chờ / hành động kế tiếp (cập nhật 14/12 ~23:40)
1. **E14** (đang chạy, nguyenminhtric `nest-e14-rr-dev2-h1/h2`): dev2, `inc` vs `inc+rr` — đo riêng đóng góp của `rr`.
2. Vòng 2 (quyết định trên `dev2`, xác nhận `holdout2`): (a) khi `inc` chỉ dùng res 4 (A05); (b) dừng sớm khi R&R không cải thiện
   (lợi về thời gian — tiêu chí phụ của đề); (c) ruin theo vùng giữa tấm.
3. Đội cần: điền AI_DISCLOSURE; quyết định push lịch sử `dev/p0` lên GitHub (chưa push).

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- Repo GitHub đã public (14/12), trùng B0. Chưa push lịch sử P0 — chờ user quyết định.
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
