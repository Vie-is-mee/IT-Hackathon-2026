# 07 — HANDOFF ĐẦY ĐỦ CHO AGENT TIẾP THEO (đọc file này trước tiên)

> **Cập nhật lần cuối:** 17/12/2026 ~15:10 (GMT+7) · nhánh `dev/p0` (commit đóng băng benchmark `f2c0b93`) · **Đã hoàn tất cả 4 Trụ cột (`04fa744` → `7fb4b47` → `1ef0340` → `f2c0b93`)**
> File này tự đủ ngữ cảnh. Các file khác: `05_DECISION_LOG.md` (nhật ký thí nghiệm chi tiết, nguồn sự thật về số liệu),
> `06_HANDOFF_AND_STATUS.md` (tóm tắt ngắn), `02_RESEARCH_MATRIX.md` (nguồn paper R1–R10), `03_EXPERIMENT_PROTOCOL.md`.
> Quy ước: agent nào làm tiếp thì **cập nhật mục 0, 6, 7, 8** của file này sau mỗi mốc (kết quả mới, job mới, quyết định mới).

---

## 0. Tóm tắt 30 giây (trạng thái hiện tại)

- **Bài toán:** xếp tối đa số **bộ rập hoàn chỉnh** lên tấm vải L×W = 6000×1500 mm, khe cắt ≥ 1 mm, xoay tự do (không lật),
  ≤ 120 s/bộ test. Điểm WA = L·W − n·A_set (nhỏ hơn tốt hơn; WA bằng nhau ⇒ chạy nhanh hơn thắng). Dùng điểm **strict**
  (1 lỗi bất kỳ ⇒ n = 0).
- **Bản mặc định đã chốt & xác nhận (`C3.1 + P2/P3/P4`, commit đóng băng `f2c0b93`, 17/12):** nền `C2` gia cố (`mrr4`, `sep=1.005`, `wall_reclaim=True`, `conc=[0.01,0.01]`, `n_container_samples=50`) + `sym_dedup` (`Fraction` + KMP $O(k)$) + `Trans-SLP/HiGHS` (`slp_rescue.py`, `1,8 s`) + bộ giải lai hình học thuần túy (`geometric_solver.py`, `geo_hybrid=None`) + cứng hóa vòng đời/IPC/HMAC (`C2.1`) + `validator.py` 2 chế độ + `interfaces.py` + fallback `< 1 ms` sang `C1` + Web Demo offline 4 màn hình (`nesting/web/`).
- **Trụ cột 4 — Kết quả xác nhận độc lập & ablation cùng lõi `sparrow` (commit `f2c0b93`, 18/18 kernel Kaggle CPU `COMPLETE` = `1` preflight + `1` OOD83 + `8` Exp A + `8` Exp B; 600/600 output tái kiểm định cục bộ `competition_strict` `0` sai lệch, tóm tắt JSON tại `nesting/results/p4_summary/`):**
  - **Exp B (`holdout4`, 150 ca MỚI CHƯA DÙNG, 115 cụm, 100 s, `A0_free` vs `HEAD`):** `300/300` `valid_pos`, `0` TO (`wall_max = 99,50 s`), **`2.629 → 2.717 (+88 bộ)`**, **`83W/0L/67T`** (`p = 2,068×10⁻²⁵`), **`WA: 305,36 → 273,19 m²` (`−32,17 m² / −10,54%`)**, CI 95% cluster bootstrap **`[+22,58, +46,13] m²`**, `util: 77,38% → 79,76%` (`69,62–85,86%`). `novel` (109 ca, 94 cụm): `+58 bộ, 56W/0L/53T, −21,41 m²`; `prior_overlap` (41 ca, 24 cụm): `+30 bộ, 27W/0L/14T, −10,76 m²` (`94 + 24 = 118 ≠ 115` do `3` cụm hỗn hợp `c001`, `c048`, `c068`).
  - **Exp A (`ablation60`, 60 ca mới, 5 arm × 60 = 300 lượt @ 100 s, cân bằng 12/12 vị trí):** `A0_free` `1.049` → `A1_mrr4` **`1.087` (`+38`, `35W/0L/25T`, `−14,13 m²`)** → `A2_wall_conc` `1.087` (`2W/2L/56T`) → `A3_no_slp` `1.088` (`3W/2L/55T`) → `A4_head` **`1.089` (`+40` vs `A0`, `37W/0L/23T`, `−14,96 m²`; `0/5` lượt thử SLP cứu trên `ablation60`, `+1` vs `A3` là nhiễu ngẫu nhiên)**.
  - **OOD 83 ca (9 họ @ 30 s):** **`83/83` hợp lệ strict, `0` TO (`wall_max = 28,92 s`), `0` dưới ngưỡng** (`geometric_solver` thắng `21/83`).
  - **Độ nhạy worker `2/4/8` (cục bộ Windows 4C/8T 7,7 GB RAM, `legacy20`, 60 lượt @ 100 s):** `60/60` hợp lệ, `0` TO (`wall_max = 101,67 s`; `9/60` vượt `100 s` mềm, `0/60` vượt `120 s` cứng); `w=4` cao nhất **`373` bộ (`77,68%`, `296,8 MB`)** vs `w=8` `371` (`77,41%`, `250,9 MB`) vs `w=2` `358` (`73,24%`, 1 ca `set_000850` bị Windows RAM thấp `spawn_start_timeout` → fail-closed `n=0`, `0/600` trên Kaggle Linux).
  - **`finals_reserve`:** giữ nguyên **`138` tệp** chưa từng dùng cho Vòng Chung kết 24h.
  - **Kiểm định & kiểm toán:** **`184 passed, 1 skipped` (`test_legacy_solutions_still_valid` do không đóng gói 20 tệp B0 cũ), `16 slow deselected`, `0 failed`** Linux Kaggle (`pytest -m "not slow" --ignore=tests/test_pillar3_web.py`) + **`11/11 passed`** (`test_pillar3_web.py` cục bộ); 16 vòng kiểm toán độc lập đạt `0 CRITICAL / 0 HIGH` (tính đến cuối Trụ cột 3) + kiểm toán chốt Trụ cột 4.
- **Kết quả đánh giá hồi quy ghép cặp `E25` trên 152 ca `holdout2` (`holdout2` đã từng dùng ở E20; Kaggle Xeon 4 vCPU @ 100 s AB/BA, frozen `C2` `b0b4f4a` vs frozen `C3.1` `927d572`):**
  - **`C2 → C3.1`:** `n_strict` **2.900 → 2.904 (+4 bộ)** (`9W/5L/138T`, sign **`p = 0,424`** — hướng dương nhưng chưa đủ ý nghĩa thống kê độc lập; thống kê phụ đối đầu từng ca `WA+time`: `133W/19L`), `WA_strict` **275,51M → 274,29M mm² (−1,22M mm², −0,442%)**, hiệu suất TB **79,86% → 79,95%** (max **87,81%**), **152/152 hợp lệ strict** (đã tái xác minh độc lập cục bộ), **0 timeout**, wall med **97,86 s** (max `99,39 s`), RSS đỉnh `473,5 MB`. *(Lưu ý: `E20` và `E25` là hai lần chạy độc lập của `C2`.)*
  - Mọi thành phần đều dương trên `E25`: `C3.1_core` `+1` bộ, `sym_dedup` (98 ca đối xứng) `6W/4L (+2)`, 54 ca bất đối xứng `3W/1L (+2)`, `slp_rescue` **`+3` bộ / `0` thua** (lũy kế *tính đến E25* là `+16` / `602` lượt; cộng thêm Trụ cột 4 là **`+20` / `812` lượt Kaggle 100 s**).
  - Lưu ý trung thực về `E24` (`holdout3`, 150 ca): bản `C3` đầu (`4b161d5`, có `n_cont=30` và thiệt `−1,64 s` hạ tầng) chỉ hòa `2.827 → 2.827` (`9W/9L`, trong đó `slp_rescue` cứu `+6` bộ và `sym_dedup` `+4` bộ trên 99 ca đối xứng, nhưng `n_cont=30` + `−1,64 s` làm lõi lỗ `−6` bộ) ⇒ đã bác hoàn toàn `n_cont=30` và thu hồi trọn `1,6 s` ở `C3.1`.
- **Kết quả nền trước đó (`E20`, `holdout2` 152 ca):** `C1 → C2` tăng **2.661 → 2.900 (+239 bộ, 143W/0L/9T, `p < 1e-40`, WA −25,30%)**.
- **Rollback:** `C2.1`: `--override '{"sp_sym_dedup": false, "sp_slp_rescue": false, "geo_hybrid": false}'`; `C1`: `--override '{"engine": "raster"}'`; `B0-fixed`: `--override '{"engine": "raster", "inc": false, "rr": false}'`.
- **Hạn:** nộp vòng loại **20/12/2026 23:59**. Mã được tag lúc hết giờ là bản chấm.

## 1. Vị trí, môi trường, quy tắc bắt buộc

- Thư mục gốc: `J:\vi\AI_Competition\IT Hackathon\`
  - `repo/` — git cục bộ, nhánh `dev/p0`; tag `B0` (gốc), `C1` (`inc+rr`), `C2` (`b0b4f4a`); nhánh phụ cũ `feat/c31-sparrow-slp` ở `e5d9e06` (trước Trụ cột 1); nhánh phụ ứng viên nộp vòng loại **`feat/pillars-1-to-4`** push lên GitHub qua `Vie-is-mee` (không đụng `main`). Commit **không** ghi tên Claude / Co-Authored-By.
  - `repo/nesting/` — toàn bộ mã solver; `repo/data/ITHackathon/train/set_000000..000999.json` — dữ liệu train (1000 file).
  - `wt_b0/` — worktree ở tag B0. `CLAUDE_CODE_MASTER_PROMPT_IT_HACKATHON_2026.md` — chỉ thị điều hành (stage gate).
  - `02 - Đề thi ...docx`, `03 - Thể lệ ...docx` — đề + thể lệ gốc.
- Máy: Windows 11, i5-1135G7 4C/8T, RAM 7,7 GB. Python `I:\Python` 3.11.8. **PYTHONPATH mặc định = `I:\Python_Libraries`**
  (đừng ghi đè; nối thêm: `PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH"`). Mọi thứ cài/tải đặt ở ổ **I:**.
  - spyrrow 0.10.0 cài tại `I:/pylibs/spyrrow` (pip --target); wheel Linux cp310–313 ở `I:/pylibs/wheels`.
- Quy tắc từ chỉ thị + user:
  - Không push / public repo / xóa file / force-push / sửa form đăng ký; không gửi dữ liệu mật / PII ra ngoài.
  - Hỏi trước khi chạy > 1 giờ trên tài nguyên trả phí. Kaggle CPU miễn phí thì user đã cho phép.
  - Không tuyên bố kết quả chưa đo. Báo cả kết quả âm.
  - Không nhận dạng test / tra layout dựng sẵn.
  - Trả lời user bằng **tiếng Việt**.
- **Thể lệ (Điều 9):** được dùng thư viện / mã nguồn mở có giấy phép phù hợp, **phải khai báo**.
  - sparrow MIT, spyrrow MIT, jagua-rs MPL-2.0 (dùng nguyên dạng).
  - Đã khai báo đầy đủ tại `AI_DISCLOSURE.md`, `THIRD_PARTY_NOTICES.md` và `README.md`.
  - Giám khảo vòng sau có tiêu chí "phần việc tự làm": phần quy đổi knapsack → strip, leo thang n, validator, chọn góc
    là đóng góp của đội. Nêu rõ khi thuyết trình.

## 2. Kaggle (chạy benchmark CPU)

- Credentials: `J:/.kaggle/account_*` (KHÔNG phải I:).
  - Đang dùng cho dự án này (4 tài khoản): `account_khiem` = **khiemvn**, `account_triet_2` = **nguyenminhtric**, `account_ky` = **nguyenky2k6**, `account_manh_1` = **namle90** (cả 4 đều đã có đủ `nest-train-data` và `nest-wheels`).
  - **CẤM** tài khoản cá nhân `account_vi`.
  - nguyenminhtric có dataset / notebook riêng của user: không đụng cái cũ, chỉ tạo mới (private).
  - Trên khiemvn và nguyenminhtric có kernel CS331 (`cs331-v2-*`) của phiên khác: **không đụng**. Lúc 00:00 15/12, e168 và
    e169 trên khiemvn đã QUEUED hơn 2 giờ; phiên CS331 tự lo.
- Dataset private:
  - `khiemvn/nest-train-data`, `nguyenminhtric/nest-train-data` (dữ liệu train);
  - `khiemvn/nest-wheels` (4 wheel spyrrow).
  - Cả 4 tài khoản trên đều đã có đủ dataset private `nest-train-data` và `nest-wheels` (4 wheel `spyrrow`).
- Dựng notebook:
  ```bash
  cd repo/nesting
  python benchmarks/kaggle/build_kernel.py --owner khiemvn --slug <slug> --out <dir> [--wheels nest-wheels] \
     --cmd "python benchmarks/ab_interleave.py --split dev2 --slice 0:20 --time 100 --run-a <A> --run-b <B> --override-b '{\"engine\": \"sparrow\"}'"
  KAGGLE_CONFIG_DIR=J:/.kaggle/account_khiem kaggle kernels push -p <dir>
  ```
  - Notebook CPU, private, không internet; mã nhúng base64.
  - **Không nhúng wheel vào notebook**: notebook 5 MB bị lỗi 400, nên phải dùng dataset.
  - Cell cài spyrrow sẽ `import spyrrow` để fail sớm.
  - Kết quả nằm ở `results.tgz` (chứa `results/runs/<RUN>/records.jsonl`).
- Thu kết quả (tar trên Windows cần `--force-local` vì đường dẫn có `I:`):
  ```bash
  KAGGLE_CONFIG_DIR=J:/.kaggle/account_khiem kaggle kernels output khiemvn/<slug> -p <dir>
  ```
  Giải nén `results.tgz`, gộp `records.jsonl` các phần vào `repo/nesting/results/runs/<RUN>/`, rồi chạy
  `python benchmarks/compare_runs.py results/runs/<A> results/runs/<B>`.
- Luật an toàn:
  - 1 thí nghiệm = 1 tài khoản (nhiều kernel cùng tài khoản thì được);
  - poll trạng thái thưa (≥ 3–4 phút);
  - QUEUED > 5 phút ⇒ hủy rồi đẩy lại cùng tài khoản;
  - kiểm slot fail-closed (timeout = bận);
  - không tunnel / keep-alive.
- Script theo dõi: `I:/tmp/claude/s/266576807068/scratchpad/kg/watch3.sh acc:owner/slug ...` chỉ in khi trạng thái đổi.
  Thư mục scratchpad này có thể bị xóa; nếu mất thì viết lại vòng lặp `kaggle kernels status`.

## 3. Kiến trúc mã (`repo/nesting/`)

| File | Vai trò |
|---|---|
| `solver.py` | CLI `python solver.py in.json out.json --time 100 [-v] [--workers N] [--override JSON]`. `DEFAULT_CFG` là **`C3.1 + P2`** (`engine="sparrow", geo_hybrid=None, sp_orient="mrr4", sp_sep=1.005, sp_wall_reclaim=True, sp_conc=[0.01,0.01], sp_sym_dedup=True, sp_slp_rescue=True, sp_slp_max_s=1.8, inc=True, rr=True`). Nếu thiếu `spyrrow` hoặc gặp ca vượt trần ⇒ rơi tức thì `< 1 ms` về đường dự phòng thuần Python `C1` (`inc + rr`). `dump` ghi JSON nguyên tử + kiểm lại strict + khôi phục checkpoint HMAC-SHA256. |
| `sparrow_engine.py` | Engine `C3.1`: quy đổi knapsack→strip, leo thang có khung, `wall_reclaim`, `mrr4` + `sym_dedup` (`Fraction` + KMP $O(k)$) + mở góc chéo, đồng hồ `monotonic`, IPC `Pipe` không chặn, `_BoundedValidator` khởi động song song & `_is_fast_prep_safe`, gọi tầng cứu `slp_rescue` trong cửa sổ dự phòng. |
| `slp_rescue.py` | Nén hậu xử lý `Trans-SLP / HiGHS` `float64` (LP thưa + `STRtree` thuần hộp bao theo lô + backtrack chọn lọc theo nút vi phạm + xác minh strict) cứu đơn điệu các ca sát biên. |
| `compact.py` | `Layout`, `improve` / `improve_layout` (nén vector + nhồi bộ), dùng cho đường dự phòng `C1` / `B0-fixed`. |
| `validator.py` | Oracle độc lập: strict / raw, AABB broad-phase + shapely distance, schema chặt. `check(inp, out)`, `validate_input`, `upper_bound`. |
| `checker.py` | Checker bản B0 (tương thích ngược, ủy quyền sang `validator.py`). |
| `benchmarks/run_bench.py` | Chạy solver trên danh sách ca, ghi `results/runs/<id>/records.jsonl` (n_strict, WA, wall, RSS, valid). `--hard-timeout`. |
| `benchmarks/ab_interleave.py` | A/B ghép cặp từng ca, đảo AB/BA xen kẽ; hỗ trợ `--override-a/b` và `--solver-dir-a/b`. |
| `benchmarks/compare_runs.py` | Tổng n / WA, thắng / thua, sign test, wall max, timeout. |
| `benchmarks/splits.json` | `legacy20` (20), `dev` (60), `holdout` (150 — E13), `dev2` (60), `holdout2` (152 — E20 & hồi quy E25), `dev3` (60 — E22/E23), `holdout3` (150 — E24), `ablation60` (60 — Exp A), `holdout4` (150 — Exp B), `finals_reserve` (**138** — giữ sạch cho Chung kết). Kèm `splits_p4_meta.json`, `p4_harness.py`, `analyze_p4.py`, `gen_ood_suite.py` (83 ca OOD). |
| `experiments/` | Prototype: `omp_proto.py` (E04), `nfp_blf.py` (E06), `inc_compact.py` (E07–E11), `sparrow_proto.py`, `sparrow_ladder.py`, `sparrow_params.py` (E16), `e21_fixed_n_replay.py` (E21/E22). |
| `tests/` | Bộ kiểm thử pytest: `184 passed, 1 skipped` (`test_legacy_solutions_still_valid`), `16 slow deselected` (`-m "not slow" --ignore=tests/test_pillar3_web.py` trên Linux Kaggle) + `11/11 passed` (`test_pillar3_web.py` cục bộ), gồm `test_solver_p0.py`, `test_validator.py`, `test_raster_safety.py`, `test_sparrow_hardening.py`, `test_c21_lifecycle.py`, `test_slp_rescue.py`, `test_pillar2_ood.py`, `test_pillar3_web.py`. |

Dữ liệu train (đo 15/12):
- UB = ⌊LW / A_set⌋ từ 6 đến 44 (trung vị 21);
- 9–40 mảnh mỗi bộ;
- tối đa 1.428 mảnh ở UB;
- **không có hình tròn** (code vẫn hỗ trợ tròn);
- 56% mảnh có hộp bao theo trục lệch ≤ 1% so với hộp bao xoay nhỏ nhất, tức phần lớn mảnh đã nằm theo trục.

## 4. Lịch sử thí nghiệm (tóm tắt; chi tiết + số liệu ở `05_DECISION_LOG.md`)

| Mã | Nội dung | Kết quả | Quyết định |
|---|---|---|---|
| P0 | sửa lỗi hợp lệ, timeout, validator | — | nền B0-fixed |
| A04 | đo khe / mật độ | khe láng giềng trung vị 1,02 mm; mật độ 0,67–0,77; raster res 4 làm mảnh phình 9–14% | xác định nút thắt: raster bảo thủ + tìm kiếm nông |
| E04 | OMP + GLS trên raster | 331 vs 335 | loại |
| E05 | res 2 | +3 / 343 @240 s, p = 0,375 | loại |
| E06 | NFP bằng Python | 0,45 s / NFP, quá chậm | loại |
| E07 / E08 | `inc` nén chính xác khi đặt | dev60 947 → 969 (22 / 0) | **giữ** |
| E09 | greedy_frac 1,0 | +1, p = 1 | loại |
| E10 | raster "tight" | n giảm | loại |
| E11 / E12 | `rr` ruin & recreate | dev60 +2 (3 / 1) | giữ (gộp vào C1) |
| E13 | holdout150: B0-fixed vs inc+rr | **2.511 → 2.585 (+74, 70 / 0)**, 150 / 150 hợp lệ | **C1 = mặc định** |
| Chẩn đoán | worker inc+rr | mỗi worker chỉ **1–2 lượt greedy / 40 s**, R&R 2–9 lần thử | tìm kiếm quá nông ⇒ cần bộ máy va chạm nhanh |
| E15-proto | sparrow leo thang n (cục bộ, 6 ca dev2, 95 s) | 6→7, 16→17, 9→10, 13→14, 26→28, 30→31 (100 → 107), strict hợp lệ; n+1 thất bại còn dài hơn L 1,5–5,9% | đưa vào engine tùy chọn; chờ A/B |
| E14 | dev2: inc vs inc+rr (Kaggle) | 1.018 → 1.019 (1 / 0) | rr đóng góp nhỏ |
| E16 / E16b | biến thể góc & đa tiến trình sparrow (cục bộ, 4 ca) | giới hạn góc thắng free mọi ca (−1,4…−5,5%); `o4x2`/`o4x4` thua `ortho4` 1×4w trên 4/4 ca | giữ 1 tiến trình 4 luồng; `sp_orient` mặc định `mrr4` |
| E15 | dev2 (60): C1 vs sparrow-free (Kaggle khiemvn @100 s) | **1.019 → 1.073 (+54; 45/1, p < 1e-4)**, WA −16,95%, 60/60 hợp lệ, RSS 1.733 → 298 MB | **giữ hướng sparrow** |
| E17 | dev2 (60): sparrow-free vs sparrow-mrr4 (Kaggle nguyenminhtric @100 s) | **1.075 → 1.111 (+36; 29/0, p < 1e-4)**, WA −10,14%, 60/60 hợp lệ (tổng C1→mrr4: +92 bộ, 57/0/3, util 80,02%) | **mrr4 thắng tuyệt đối** |
| E18 / E18b / E18c | hardening + 15 biến thể × 12 ca sát nút dev2 @ 60 s + phát hiện `wall_reclaim` | vá lỗi `f32` lệch tọa độ `±2e6`, `r=750`, overshoot, mật độ thấp, góc chéo; `sep=1.005`, `conc=(0.01,0.01)`, `wall_reclaim` thắng; bác warm-start/restart/`mix8`/`poly002` | tích hợp vào `v2_geom` |
| E19a / E19b | dev2 (60) @ 100 s: E17base vs `v2_geom` (khiemvn); `v2_geom` vs `v2_tuned` (nguyenminhtric) | `v2_geom` **1.112 → 1.117 (+5, 6/1)** (lặp E19b_A: 1.116), 120/120 hợp lệ, `min_gap 1,0044`; `v2_tuned` 1.111 (−5, 1/6) | **freeze `C2 = v2_geom`**, loại `v2_tuned` |
| **E20** | **`holdout2` (152 ca) @ 100 s: `C1` vs `C2` (`khiemvn`, 4×38)** | **`2.661 → 2.900 (+239, +9,0%; 143/0/9, p < 1e-40)`**, WA −25,3%, util 79,82%, 152/152 hợp lệ, RSS 380 MB | **chốt `C2`** |
| **C2.1 / E22** | cứng hóa monotonic/IPC/HMAC + chia `dev3` (60) & `holdout3` (150) + sàng lọc `DEV3_FRONTIER12` | 150/150 test PASS; `sym_dedup` & `30/25` dương trên `dev3` | nền `C2.1` |
| **E23a–d** | `dev3` (60 ca) @ 100 s AB/BA + tích hợp `slp_rescue` (4 vòng audit) | `C3c` `1.111 → 1.115` (+4, 6W/2L); bác `ps=0.0005` & `conc=None`; `slp_rescue` cứu `+7` bộ / `0` thua | freeze `C3` thử `holdout3` |
| **E24** | `holdout3` (150 ca unseen) @ 100 s: frozen `C2` vs `C3` (`4b161d5`) | `2.827 → 2.827` (`9W/9L`, `slp_rescue` `+6`, `sym_dedup` `+4` trên 99 ca đối xứng; `n_cont=30` + `−1,64 s` gây lõi `−6`) | **BÁC `n_cont=30`**, sửa thành `C3.1` |
| **E25** | **`holdout2` (152 ca, đánh giá hồi quy ghép cặp) @ 100 s: frozen `C2` (`b0b4f4a`) vs `C3.1` (`927d572`)** | **`2.900 → 2.904 (+4; 9W/5L, p=0,424)`**, WA −1,22M (−0,442%), util **79,95%** (max 87,81%), 152/152 hợp lệ, `slp_rescue` `+3/0` | **giữ `C3.1` làm mốc an toàn** |
| **P1–P3** | Tuân thủ/SBOM/Word v2 (`04fa744`), `validator` 2 chế độ + `geometric_solver` + OOD 83 (`7fb4b47`), Web Demo offline 4 tab (`1ef0340`) | 10 vòng audit thêm (`0C/0H`), 2 vòng Chrome QA, `11/11` web test PASS | **chốt nền Trụ cột 1–3** |
| **P4 (Exp A)** | `ablation60` (60 ca mới, 5 arm × 60 = 300 lượt @ 100 s, `f2c0b93`) | `A0_free` `1.049` → `A1_mrr4` `1.087` (`+38, 35W/0L`) → `A2` `1.087` → `A3` `1.088` → `A4_head` `1.089` (`+40, 37W/0L, ΔWA −14,96 m²`; `0/5` SLP cứu) | **chứng minh đóng góp `MRR4` trên cùng lõi** |
| **P4 (Exp B)** | **`holdout4` (150 ca MỚI, 115 cụm @ 100 s, `A0_free` vs `HEAD` `f2c0b93`)** | **`2.629 → 2.717 (+88; 83W/0L/67T, p=2,07e-25)`**, `ΔWA −32,17 m² (−10,54%)`, CI 95% `[+22,58, +46,13] m²`, `300/300` hợp lệ (`600/600` tái kiểm cục bộ), SLP `+4/18` | **xác nhận mù 1 lượt thành công** |
| **P4 (OOD83 + C3)** | `OOD83` @ 30 s Kaggle 4 vCPU + `workers3` `2/4/8` cục bộ `legacy20` (60 lượt @ 100 s) | `OOD83`: **`83/83` hợp lệ, `0` TO, `0` dưới ngưỡng** (`geo` thắng `21/83`); `workers3`: `60/60` hợp lệ (`w4=373` > `w8=371` > `w2=358`) | **chốt Trụ cột 4** |

Bài học rút ra:
1. Đo chẩn đoán trước khi tinh chỉnh. Chẩn đoán "1–2 lượt greedy" mới cho thấy tinh chỉnh tham số là đường cụt.
2. Một bộ máy đã kiểm chứng (sparrow) hơn hẳn việc tự viết lại thuật toán bằng Python.
3. Thước đo liên tục (chiều dài với n cố định) ít nhiễu hơn n, nên dùng nó để chọn cấu hình rồi mới A/B bằng n.
4. Mọi lựa chọn chỉnh trên dev2 phải xác nhận trên `holdout2` (chưa dùng) để tránh overfit.

## 5. Các phép đo / lệnh quan trọng

```bash
cd "J:/vi/AI_Competition/IT Hackathon/repo/nesting"
# chạy engine sparrow 1 ca (in trace leo thang)
PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python experiments/sparrow_ladder.py set_000266.json --time 95
# so biến thể cấu hình (ghi results/exp/E16_sparrow_params.jsonl)
PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python experiments/sparrow_params.py --cases set_000266.json:18 set_000590.json:15 set_000923.json:32 set_000040.json:8 --time 40 --variants free ortho4 --seeds 2
# solver đầy đủ với engine sparrow
PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python solver.py ../data/ITHackathon/train/set_000300.json out.json --time 100 -v --override '{"engine": "sparrow"}'
```

Biến thể trong `sparrow_params.py`:
- `free`, `ortho4`, `deg45`, `deg180`;
- `mrr4`: 4 góc vuông quanh góc hộp bao nhỏ nhất của mảnh;
- `mix8`: ortho4 ∪ mrr4;
- `w2`;
- `o4x2` / `o4x4`: 2 / 4 tiến trình song song với seed khác nhau, lấy min;
- `conc`, `samp`.

## 6. Job đang chạy (cập nhật mỗi khi đổi)

| Job | Tài khoản / kernel | Nội dung | Đẩy lúc | Trạng thái | Thu kết quả |
|---|---|---|---|---|---|
| E14 | nguyenminhtric | dev2: inc vs inc+rr | 14/12 23:12 | **XONG, đã gộp + ghi log** | `E14_A/B` |
| E15 | khiemvn `nest-e15-sparrow-dev2-p1/p2/p3` | dev2 3 × 20 ca: C1 vs sparrow-free | 14/12 23:59 | **XONG, đã gộp + ghi log** | `E15_A_c1_dev2_t100`, `E15_B_sparrow_dev2_t100` |
| E16 / E16b | cục bộ | biến thể góc + `o4x2`/`o4x4` | 15/12 | **XONG, đã ghi log** | `results/exp/E16_sparrow_params.jsonl` |
| E17 | nguyenminhtric `nest-e17-orient-dev2-h1/h2` | dev2 2 × 30 ca: sparrow-free vs sparrow-mrr4 | 15/12 00:37 | **XONG, đã gộp + ghi log** | `E17_A_spfree_dev2_t100`, `E17_B_spmrr4_dev2_t100` |
| E18b / E18c | khiemvn / nguyenminhtric `nest-e18{b,c}-sweep-p1..3` | 12 ca sát nút dev2 × 15 biến thể @ 60 s | 16/12 00:54 | **XONG, đã ghi log** | `results/exp/E18b_sweep.jsonl`, `E18c_sweep.jsonl` |
| E19a | khiemvn `nest-e19a-geom-dev2-p1/p2/p3` | dev2 3 × 20 ca @ 100 s AB/BA: E17_B base vs `v2_geom` | 16/12 01:41 | **XONG, đã gộp + ghi log (1.112 → 1.117, 6/1)** | `E19a_A_e17base_dev2_t100`, `E19a_B_v2geom_dev2_t100` |
| E19b | nguyenminhtric `nest-e19b-tuned-dev2-p1/p2/p3` | dev2 3 × 20 ca @ 100 s AB/BA: `v2_geom` vs `v2_tuned` | 16/12 01:41 | **XONG, đã gộp + ghi log (1.116 → 1.111, 1/6, REJECT)** | `E19b_A_v2geom_dev2_t100`, `E19b_B_v2tuned_dev2_t100` |
| E20 | khiemvn `nest-e20-holdout2-p1/p2/p3/p4` | **HOLDOUT2 (152 ca)** 4 × 38 ca @ 100 s AB/BA: `C1` vs freeze `C2` (`v2_geom`) | 16/12 03:00 | **XONG, đã gộp + audit 152/152 + chốt `C2`** | `E20_A/B` |
| E22–E23d | 4 tài khoản (`khiemvn`, `nguyenminhtric`, `nguyenky2k6`, `namle90`) | Sàng lọc `DEV3_FRONTIER12` + 4 lượt đủ 60 ca `dev3` @ 100 s AB/BA | 16/12 | **XONG, đã ghi log (`05_DECISION_LOG.md`)** | `I:\tmp\kaggle_e22_out`, `kaggle_e23*_out` |
| E24 | 4 tài khoản (8 × 18–19 ca) | **HOLDOUT3 (150 ca unseen)** @ 100 s AB/BA: frozen `C2` vs `C3` (`4b161d5`) | 16/12 | **XONG (9W/9L → bác `n_cont=30` & vá `−1,64 s` thành `C3.1`)** | `I:\tmp\kaggle_e24_out` |
| E25 | 4 tài khoản (`nest-e25-holdout2-p1..p8`, 8 × 19 ca) | **HOLDOUT2 (152 ca, đánh giá hồi quy ghép cặp)** @ 100 s AB/BA: frozen `C2` (`b0b4f4a`) vs frozen `C3.1` (`927d572`) | 16/12 23:46 | **XONG, 8/8 COMPLETE, audit 152/152 (+4 bộ, p=0,424, WA −0,442%)** | `I:\tmp\kaggle_e25_out` |
| P4 (18 kernel Kaggle) | 4 tài khoản (`preflight-test`, `ood83-t30`, `expa-p1..p8`, `expb-p1..p8`) | Preflight + `OOD83` @ 30 s + `Exp A` (`ablation60`, 5 arm) + `Exp B` (`holdout4`, 150 ca) | 17/12 13:36–13:47 | **XONG, 18/18 COMPLETE, tái kiểm cục bộ 600/600 (`0` sai lệch)** | `I:\tmp\kaggle_p4_out`, `results/p4_summary/` |
| P4 (Exp C3 cục bộ) | Windows i5-1135G7 4C/8T | `workers3` `2/4/8` xen kẽ trên `legacy20` (60 lượt @ 100 s) | 17/12 13:49 | **XONG, 60/60 hợp lệ (`w4=373`, `w8=371`, `w2=358`)** | `I:\tmp\p4_workers_local`, `results/p4_summary/workers_local_report.json` |

## 7. Việc tiếp theo (trước hạn 20/12/2026 23:59)

1. **Đã hoàn thành cả 4 Trụ cột (`04fa744` → `7fb4b47` → `1ef0340` → `f2c0b93` + commit docs Trụ cột 4):**
   - Đã chốt `DEFAULT_CFG` sang `C3.1 + P2`, vượt 16 vòng kiểm toán độc lập (`0C/0H` tính đến cuối Trụ cột 3) + kiểm toán chốt Trụ cột 4, kiểm thử `184 passed, 1 skipped, 16 slow deselected` trên Linux Kaggle + `11/11` `test_pillar3_web.py` cục bộ, `Exp A/B` (`600/600` tái kiểm cục bộ), `OOD83` (`83/83`), `workers3` (`60/60`), cập nhật đủ tài liệu & xuất lại bản sao `Hồ sơ đăng ký IT Hackathon 2026 - Nhóm Tấc_v2.docx`, và push nhánh phụ **`feat/pillars-1-to-4`** lên GitHub qua `Vie-is-mee` (không đụng `main`; nhánh cũ `feat/c31-sparrow-slp` dừng ở `e5d9e06`).
2. **Việc của đội (không tự làm):**
   - Review và merge nhánh phụ **`feat/pillars-1-to-4`** vào `main` trước khi gắn tag nộp vòng loại `20/12/2026 23:59`.
   - Điền lại `AI_DISCLOSURE.md` theo mẫu chính thức BTC và tự rà lại từng file nguồn.
   - Chép số liệu thật từ `docs/thuyet-minh.md` vào hồ sơ đăng ký.
   - Hỏi BTC các câu hỏi mở ở `00 §3` (strict vs raw, cách đo thời gian, checker chính thức, môi trường chấm có cài được wheel `spyrrow==0.10.0` không — nếu không, solver tự fallback `< 1 ms` sang `C1`).
3. **Hướng mở rộng nếu vào chung kết (26–27/12):**
   - Dừng sớm khi `n+1` vô vọng (tối ưu tiêu chí phụ thời gian chạy mà không giảm `n`).
   - Điểm cắm ràng buộc chung kết (canh sợi/góc hạn chế, vùng cấm lỗi vải, nhiều tấm/nhiều loại bộ) đã ghi ở `01 §6`.

## 8. Rủi ro / điều cần nhớ

- **Môi trường chấm chưa công bố.** Đã tách `requirements-base.txt` (thuần Python `C1`) và `requirements.txt` (`+ spyrrow==0.10.0`) kèm `scripts/smoke_check.py`. Nếu thiếu `spyrrow`, engine tự fallback `< 1 ms` sang `C1`.
- **sparrow không tất định theo máy** (dừng theo thời gian). Seed cố định chỉ tất định khi dùng `max_evaluations`.
- `min_items_separation = 1.005` kèm `wall_reclaim = True` và `conc = [0.01, 0.01]` trong mặc định `C3.1`. Mọi lời giải đều qua `validator.check()` strict trước khi nhận.
- **Thời gian:** ladder dùng hết ngân sách (`sp_hard = 97,45 s`, `slp_rescue` tối đa tới `99,35 s` với `--time 100`). Giới hạn cứng của đề là 120 s.
- **Các split đã dùng:** `legacy20`, `dev`, `holdout` (E13), `dev2`, `holdout2` (E20 & E25), `dev3` (E22/E23), `holdout3` (E24), `ablation60` (Exp A), `holdout4` (Exp B) = **862** tệp. Chỉ còn đúng **`138` tệp `finals_reserve`** chưa từng sử dụng — **bắt buộc giữ sạch cho Vòng Chung kết 24h**.
- Không chạy 2 benchmark đo thời gian song song trên laptop (chỉ 4 lõi thật).
