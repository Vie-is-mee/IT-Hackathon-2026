# 06 — Handoff & status

> **Agent mới: đọc `07_AGENT_HANDOFF_FULL.md` trước** (đầy đủ ngữ cảnh, job đang chạy, việc tiếp theo).

**Cập nhật:** 17/12/2026 · **Stage hiện tại:** 6 (đã hoàn tất 4 Trụ cột: `04fa744` → `7fb4b47` → `1ef0340` → `f2c0b93`, 16 vòng kiểm toán độc lập đạt `0 CRITICAL / 0 HIGH` tính đến cuối Trụ cột 3 + kiểm toán chốt Trụ cột 4) · **Nhánh:** `dev/p0` (commit đóng băng benchmark `f2c0b93`; nhánh phụ `feat/pillars-1-to-4` để đội review — `feat/c31-sparrow-slp` cũ dừng ở `e5d9e06` trước Trụ cột 1).

## Bản tốt nhất đã kiểm
- **`C3.1 + P2/P3/P4` (mặc định hiện hành, `f2c0b93`, 17/12):** engine `sparrow` gia cố (`mrr4 + wall_reclaim + sep=1.005 + conc=(0.01,0.01)`) + khử đối xứng quay chính xác `Fraction` + KMP $O(k)$ (`sym_dedup`) + nén hậu xử lý `Trans-SLP/HiGHS` (`slp_rescue` `1,8 s`) + bộ giải lai hình học thuần túy (`geometric_solver.py`, `geo_hybrid=None`) + cứng hóa vòng đời/IPC/HMAC (`C2.1`) + `validator.py` 2 chế độ + fallback `< 1 ms` về `C1` + Web Demo offline 4 màn hình (`nesting/web/`).
- **Exp B · `holdout4` (150 ca MỚI CHƯA DÙNG, xác nhận mù 1 lượt, Kaggle @ 100 s AB/BA, `A0_free` vs `HEAD`):** **`300/300` `valid_pos`**, `0` timeout (`wall_max = 99,50 s`), `Σn_strict: 2.629 → 2.717` (**`+88 bộ`**), **`83W / 0L / 67T`** (`p = 2,068×10⁻²⁵`), **`WA_strict: 305,36 → 273,19 m²` (`−32,17 m² / −10,54%`)**, 95% paired component-cluster bootstrap CI **`[+22,58, +46,13] m²`**, hiệu suất TB **`77,38% → 79,76%`** (`69,62–85,86%`). Tách phân tầng: `novel` (109 ca): `+58 bộ, 56W/0L/53T, −21,41 m²`; `prior_overlap` (41 ca): `+30 bộ, 27W/0L/14T, −10,76 m²`. Toàn bộ **600/600** output (`Exp A + Exp B`) tái kiểm định độc lập cục bộ `competition_strict` (`0` sai lệch).
- **Exp A · `ablation60` (60 ca mới chưa dùng, 5 arm × 60 = 300 lượt @ 100 s):** `A0_free` `1.049` → `A1_mrr4` **`1.087` (`+38`, `35W/0L/25T`, `−14,13 m²`)** → `A2_wall_conc` `1.087` (`2W/2L/56T`) → `A3_no_slp` `1.088` (`3W/2L/55T`) → `A4_head` **`1.089` (`+40` vs `A0`, `37W/0L/23T`, `−14,96 m²`)**.
- **OOD 83 ca (9 họ, Kaggle @ 30 s):** **`83/83` hợp lệ strict, `0` timeout (`wall_max = 28,92 s`), `0` ca dưới ngưỡng** (`geometric_solver` thắng `21/83`).
- **Độ nhạy worker `2/4/8` (cục bộ Windows i5-1135G7 4C/8T, 7,7 GB RAM, `legacy20`, 60 lượt @ 100 s):** `60/60` hợp lệ, `0` TO (`wall_max = 101,67 s`); `w=4` đạt cao nhất **`373` bộ (`77,68%`, `296,8 MB`)** vs `w=8` `371` (`77,41%`, `250,9 MB`) vs `w=2` `358` (`73,24%`, 1 ca `set_000850` bị Windows RAM thấp `spawn_start_timeout` → fail-closed `n=0`, `0/600` trên Kaggle Linux).
- **E25 · `holdout2` (152 ca — đánh giá hồi quy ghép cặp, Kaggle @100 s AB/BA vs frozen `C2` `b0b4f4a`):** `n = 2.904` vs `2.900` (**+4 bộ**, `9W/5L/138T`, sign `p = 0,424`), `WA_strict` `275,51M → 274,29M mm²` (**−1,22M mm², −0,442%**), hiệu suất TB **79,95%** (max **87,81%**).
  - Lũy kế `slp_rescue` qua **812 lượt chạy Kaggle 100 s** *(không phải 812 ca độc lập vì `E23a–d` lặp 5 nhánh trên cùng 60 ca `dev3`; gồm `602` ở `E23a–d/E24/E25` + `60` ở `ablation60` + `150` ở `holdout4`)*: **`+20` ca cứu nội bộ (`slp_rescue_ok`) / `0` thua quan sát** (riêng so end-to-end `A4` vs `A3` trên `ablation60` là `+1 bộ, 2W/1L/57T, p = 1,0`, **`0/5` lượt thử SLP cứu trên `ablation60`**).
  - Bộ test tự động: **`184 passed, 1 skipped` (`test_legacy_solutions_still_valid` do không đóng gói 20 tệp B0 cũ), `16 slow deselected`, `0 failed`** trên Linux Kaggle (`pytest -m "not slow" --ignore=tests/test_pillar3_web.py`) + **`11/11 passed`** (`test_pillar3_web.py` cục bộ).
- **`C2` (tag `b0b4f4a`, 16/12):** Holdout2 `2.900` vs `2.661` của `C1` (+239, 143/0/9, `p < 1e-40`). Tái lập `C2.1`: `--override '{"sp_sym_dedup": false, "sp_slp_rescue": false, "geo_hybrid": false}'`.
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
   - Review PR/nhánh phụ **`feat/pillars-1-to-4`** (gồm đủ Trụ cột 1–4 từ `dev/p0`; lưu ý nhánh cũ `feat/c31-sparrow-slp` chỉ ở `e5d9e06` trước Trụ cột 1) trước khi đội tự merge vào `main` và gắn tag nộp vòng loại.
   - Điền lại [AI_DISCLOSURE.md](../AI_DISCLOSURE.md) theo mẫu chính thức của BTC (đã kê khai đủ `sparrow`/`spyrrow`/`jagua-rs`, `SciPy/HiGHS` và các phiên AI).
   - Hoàn thiện hồ sơ đăng ký (điền thông tin nhóm + chép số liệu thật từ [docs/thuyet-minh.md](thuyet-minh.md)).
   - Hỏi BTC các câu hỏi mở ở `00 §3` (strict vs raw, cách đo thời gian, môi trường chấm có cài wheel `spyrrow` không).
2. **Tùy chọn sau vòng loại (nếu có thời gian):** dừng sớm thông minh cho các ca `n+1` vô vọng (`util(n+1) > 89%` / `wmin > 6.650 mm` sau 30 s) nếu muốn tối ưu thêm tiêu chí phụ thời gian chạy (hiện ưu tiên tuyệt đối số bộ `n`).

## Giả định đang dùng
1. Điểm strict (mọi lỗi ⇒ WA = L·W) cho đến khi BTC trả lời.
2. `--time` = ngân sách end-to-end; mặc định 100 s.
3. Laptop đo: i5-1135G7 4C/8T, 7,7 GB RAM (ít RAM trống) ⇒ 4 worker.

## Blockers / cần người dùng hoặc BTC
- Nhánh phụ **`feat/pillars-1-to-4`** được push lên GitHub qua tài khoản `Vie-is-mee` (giữ nguyên `main` chờ đội tự review & merge; nhánh cũ `feat/c31-sparrow-slp` ở `e5d9e06`).
- Câu hỏi BTC ở `00 §3`.
- Quyết định công khai repo trước 26/12 (Điều 9) — đội quyết định, không tự làm.
