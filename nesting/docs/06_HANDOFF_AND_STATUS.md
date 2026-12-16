# 06 — Handoff & status

> **Agent mới: đọc `07_AGENT_HANDOFF_FULL.md` trước** (đầy đủ ngữ cảnh, job đang chạy, việc tiếp theo).

**Cập nhật:** 17/12/2026 · **Stage hiện tại:** 5 (đã chốt mặc định `C3.1` sau `E25` `holdout2` + kiểm toán 6 vòng) · **Nhánh:** `dev/p0` (commit `927d572`, push nhánh phụ `feat/c31-sparrow-slp` qua `Vie-is-mee`).

## Bản tốt nhất đã kiểm
- **`C3.1` (mặc định hiện hành, `927d572`, 17/12):** engine `sparrow` gia cố (`mrr4 + wall_reclaim + sep=1.005 + conc=(0.01,0.01)`) + khử đối xứng quay chính xác `Fraction` + KMP $O(k)$ (`sym_dedup`) + nén hậu xử lý `Trans-SLP/HiGHS` (`slp_rescue` `1,8 s`) + cứng hóa vòng đời/IPC/HMAC (`C2.1`) + khởi động song song `_BoundedValidator` + fallback `< 1 ms` về `C1`.
  - **E25 · `holdout2` (152 ca không giao `dev3`/`holdout3`, Kaggle @100 s AB/BA vs frozen `C2` `b0b4f4a`):** `n = 2.904` vs `2.900` (**+4 bộ**, `9W/5L/138T`; **`133W/19L`** theo luật WA+time), `WA_strict` `275,51M → 274,29M mm²` (**−1,22M mm², −0,44%**), hiệu suất TB **79,95%** (max **87,81%**), **152/152** hợp lệ strict, `0` timeout, wall med `97,86 s` (max `99,39 s`), RSS đỉnh `473,5 MB`.
  - Lũy kế `slp_rescue` qua 542 lượt Kaggle 100 s (`E23a–d + E24 + E25`): **`+16` bộ nguyên cứu được / `0` thua**, `542/542` hợp lệ strict, `0` timeout.
  - Bộ test cục bộ: **`176/176` `pytest -m "not slow"` PASS** (`89,94 s`), `0 CRITICAL / 0 HIGH` qua 6 vòng kiểm toán độc lập (4 vòng `slp_rescue`, 2 vòng `C3.1`).
- **`C2` (tag `b0b4f4a`, 16/12):** Holdout2 `2.900` vs `2.661` của `C1` (+239, 143/0/9, `p < 1e-40`). Tái lập `C2.1`: `--override '{"sp_sym_dedup": false, "sp_slp_rescue": false}'`.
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

## Việc đang chờ / hành động kế tiếp (cập nhật 17/12)
1. **Việc của đội (trước hạn 20/12/2026 23:59):**
   - Review PR/nhánh phụ `feat/c31-sparrow-slp` trước khi đội tự merge vào `main` và gắn tag nộp vòng loại.
   - Điền lại [AI_DISCLOSURE.md](../AI_DISCLOSURE.md) theo mẫu chính thức của BTC (đã kê khai đủ `sparrow`/`spyrrow`/`jagua-rs`, `SciPy/HiGHS` và các phiên AI).
   - Hoàn thiện hồ sơ đăng ký (điền thông tin nhóm + chép số liệu thật từ [docs/thuyet-minh.md](thuyet-minh.md)).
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
