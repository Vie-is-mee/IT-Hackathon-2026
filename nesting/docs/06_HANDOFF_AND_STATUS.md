# 06 — Handoff & status

> **Agent mới: đọc `07_AGENT_HANDOFF_FULL.md` trước** (đầy đủ ngữ cảnh, job đang chạy, việc tiếp theo).

**Cập nhật:** 16/12/2026 · **Stage hiện tại:** 4 (đã chốt mặc định `C2` sau `holdout2`) · **Nhánh:** `dev/p0` (tag cục bộ `C2`).

## Bản tốt nhất đã kiểm
- **`C2` (mặc định hiện hành, tag cục bộ `C2`, 16/12):** engine `sparrow` gia cố (`mrr4 + wall_reclaim + sep=1.005 + conc=(0.01,0.01)`) + fallback tự động `< 1 ms` về `C1`.
  - **Holdout2 (152 ca, dùng 1 lần, E20 @100 s Kaggle):** `n = 2.900` vs `2.661` của `C1` (**+239, +9,0%, 143 thắng / 0 thua / 9 hòa, `p < 1e-40`**), `WA_strict` `369,52M → 276,03M mm²` (**−25,3%**), hiệu suất TB **79,82%**, 152/152 hợp lệ strict, wall max `98,4 s`, RSS đỉnh `380 MB` (giảm 5,1×).
- **`C1` (tag `C1`, fallback thuần Python, rollback `--override '{"engine": "raster"}'`):** Holdout150 `2.585` vs `2.511` của `B0-fixed` (+74, 70/0).
- **`B0-fixed` (`--override '{"engine": "raster", "inc": false, "rr": false}'`)** · **`B0` (tag `B0`)**.

## Tái lập
```bash
cd repo/nesting
python -m pytest -m "not slow"     # nhanh
python -m pytest                   # đủ (gồm subprocess)
python benchmarks/run_bench.py --run-id <ID> --inputs legacy20 --time 60 --workers 4                 # bản dev/p0
python benchmarks/run_bench.py --run-id <ID> --solver-dir ../../wt_b0/nesting --inputs legacy20 --time 60 --workers 4   # B0
```

## Việc đang chờ / hành động kế tiếp (cập nhật 16/12)
1. **Việc của đội (trước hạn 20/12/2026 23:59):**
   - Điền lại [AI_DISCLOSURE.md](../AI_DISCLOSURE.md) theo mẫu chính thức của BTC (đã kê khai đủ `sparrow`/`spyrrow`/`jagua-rs` và các phiên AI).
   - Hoàn thiện hồ sơ đăng ký (điền thông tin nhóm + chép số liệu thật từ [docs/thuyet-minh.md](thuyet-minh.md)).
   - Quyết định merge/push nhánh `dev/p0` lên GitHub và gắn tag nộp bài.
   - Hỏi BTC các câu hỏi mở ở `00 §3` (strict vs raw, cách đo thời gian, môi trường chấm có cài wheel `spyrrow` không).
2. **Tùy chọn sau vòng loại (nếu có thời gian):** dừng sớm thông minh cho các ca `n+1` vô vọng (`util(n+1) > 89%` / `wmin > 6.650 mm` sau 30 s) nếu muốn tối ưu thêm tiêu chí phụ thời gian chạy (hiện ưu tiên tuyệt đối số bộ `n`).

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- Repo GitHub đã public (14/12), trùng B0. Chưa push lịch sử P0 — chờ user quyết định.
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
