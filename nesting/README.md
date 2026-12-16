# Giác sơ đồ cắt vải: IT Hackathon 2026 (vòng loại)

Solver cho bài toán xếp rập 2D bất quy tắc (irregular nesting): xếp tối đa số **bộ rập hoàn chỉnh** lên tấm vải `6000 × 1500 mm`, xoay tự do (không lật/không scale), khe cắt Euclid giữa mọi cặp mảnh `≥ 1 mm` (chạm mép vải được phép), giới hạn `≤ 120 s`/bộ test. Repo gồm solver hai tầng (mặc định **`C3.1`** dựa trên lõi `sparrow` gia cố + khử đối xứng quay chính xác + nén hậu xử lý `Trans-SLP/HiGHS` + cứng hóa vòng đời/HMAC, và dự phòng **`C1`** raster/FFT nén chính xác), validator hình học vector độc lập và web demo xem sơ đồ cắt.

## Cài đặt

Cần Python **3.10 trở lên** (đã kiểm nghiệm thực tế trên **Python 3.11.8** Windows và Linux Kaggle).

**1. Cài đặt đầy đủ (khuyên dùng — bật engine mặc định `C3.1` với `spyrrow==0.10.0`):**

```bash
pip install -r requirements.txt
python scripts/smoke_check.py --require-sparrow
```

**2. Cài đặt thuần Python (nếu môi trường chấm không cài được wheel Rust `spyrrow` hoặc chạy offline không có wheel `spyrrow`):**

```bash
pip install -r requirements-base.txt
python scripts/smoke_check.py --force-c1
```

> Lưu ý đóng gói: tách riêng [requirements-base.txt](requirements-base.txt) (`numpy`, `scipy`, `shapely`) và [requirements.txt](requirements.txt) (`+ spyrrow==0.10.0`) để tránh việc `pip install` dừng lỗi trước khi solver kịp chạy. Khi thiếu `spyrrow`, solver tự phát hiện trong `< 1 ms` và chạy hoàn toàn bằng đường dự phòng thuần Python **`C1`**. Kiểm kê đầy đủ giấy phép bên thứ ba (`MIT`, `BSD-3-Clause`, `MPL-2.0`, `LGPL-2.1`) xem tại [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Dữ liệu huấn luyện của ban tổ chức:

```bash
git clone https://github.com/miqua2308/ITHackathon.git ../data/ITHackathon
```

## Chạy

| Mục đích | Lệnh |
|---|---|
| Giải một bộ test (mặc định `C3.1`) | `python solver.py input.json output.json --time 100 -v` |
| Tái lập bản `C2.1` (tắt `sym_dedup` + `slp_rescue`) | `python solver.py input.json output.json --time 100 --override '{"sp_sym_dedup": false, "sp_slp_rescue": false}'` |
| Chạy đường dự phòng `C1` (raster + nén chính xác) | `python solver.py input.json output.json --time 100 --override '{"engine": "raster"}'` |
| Tái lập bản `B0-fixed` | `python solver.py input.json output.json --time 100 --override '{"engine": "raster", "inc": false, "rr": false}'` |
| Kiểm tra lời giải (validator độc lập strict) | `python validator.py input.json output.json` |
| Vẽ SVG | `python render.py input.json output.json out.svg` |
| Chạy kiểm thử hồi quy & đối kháng | `python -m pytest -q` |
| Web demo (chạy hoàn toàn offline) | `python web/server.py`, sau đó mở `http://localhost:8000` |

`--time` là ngân sách **end-to-end** tính từ lúc tiến trình khởi động (mặc định `100 s`, chừa biên an toàn ~20 s so với giới hạn cứng `120 s` của đề). Dùng `--workers` để chỉ định số luồng/tiến trình nếu cần.

## Kiến trúc & thuật toán (`C3.1`)

1. **Quy đổi bài toán knapsack → chuỗi bài toán quyết định strip packing ([sparrow_engine.py](sparrow_engine.py)).** Với số bộ `n`, giải bài toán xếp dải cao `W`, `demand = n × quantity` bằng lõi nguồn mở `sparrow` (MIT, Gardeyn et al. 2025) / `jagua-rs` (MPL-2.0) qua `spyrrow 0.10.0`.
2. **Đóng góp kỹ thuật của đội trên lõi `sparrow`:**
   - **Thu hồi đệm mép vải (`wall_reclaim`):** `jagua-rs` tự chừa khoảng cách `sep` ở cả 4 mép biên (gây hao `2·sep` trên cả `W` và `L`), trong khi đề cho phép chạm mép vải. Solver chạy dải cao `H_eff = W + 2·sep − 0,004`, kiểm độ rộng thật `real_span ≤ (L, W)` trực tiếp trên luồng `ProgressQueue`, rồi tịnh tiến cứng toàn bộ bố cục về sát `(0, 0)` (bảo toàn 100% khoảng cách cặp và phép xoay cứng).
   - **Chọn góc xoay `mrr4` + khử đối xứng quay chính xác (`sym_dedup`) + mở góc chéo:** 4 góc vuông quanh hình chữ nhật bao xoay nhỏ nhất (MRR) giúp tăng mật độ mạnh so với xoay tự do thuần; các mảnh có đối xứng quay chính xác 90°/180° (kiểm toán không sai số bằng `fractions.Fraction` + KMP tuyến tính $O(k)$) được khử góc dư thừa giúp tăng tốc tìm kiếm mà không ảnh hưởng ca bất đối xứng; mảnh không vừa ở `mrr4` tự động mở sang xoay tự do.
   - **Nén hậu xử lý `Trans-SLP / HiGHS` trong cửa sổ dự phòng ([slp_rescue.py](slp_rescue.py)):** khi lượt biên `n = lo + 1` kết thúc sát nút (`L < real_span_x ≤ L + 45 mm`), solver chạy quy hoạch tuyến tính tuần tự tịnh tiến ở `float64` (HiGHS sparse LP + `STRtree` thuần hộp bao theo lô + backtrack chọn lọc + xác minh lại strict) trong cửa sổ nhàn rỗi `97,55→99,35 s`, cứu đơn điệu thêm `+1` bộ nguyên (`+16` bộ / `0` thua qua **602 lượt chạy Kaggle 100 s**: 5 nhánh trên 60 ca `dev3` + 150 ca `holdout3` + 152 ca `holdout2`).
   - **Chống mất chính xác `f32`, an toàn vòng đời & khôi phục HMAC (`C2.1`/`C3.1`):** căn tâm đa giác ở `float64`, `sep = 1,005 mm`, `conc = (0,01, 0,01)`, đồng hồ `monotonic` thống nhất, IPC không chặn, `_BoundedValidator` khởi động song song với rào cản `_is_fast_prep_safe`, và checkpoint đĩa xác thực **HMAC-SHA256**.
   - **Leo thang có khung chống overshoot (`bracketed escalation`):** thăm dò `n_start = 0,5·UB` có giới hạn thời gian và tự lùi khi mật độ thấp; các bước nhảy `⌊n·L/w⌋` có trần thời gian và thu hẹp khung / nhị phân `O(log)` nếu nhảy quá đà; cấp trọn ngân sách ở đúng biên `lo + 1`.
3. **Đường dự phòng thuần Python `C1` ([solver.py](solver.py), [compact.py](compact.py)).** Raster bảo thủ (mặt nạ tròn chính xác + `safe_quad_segs`) + tương quan FFT BLF + nén chính xác từng mảnh ngay khi đặt (`Packer.run_inc`, Umetani & Murakami 2022) + `ruin_recreate` đuôi (Schrimpf et al. 2000), đa tiến trình `Process + Queue` có checkpoint và dừng cứng.
4. **Kiểm chứng bắt buộc ([validator.py](validator.py)).** Mọi nghiệm ứng viên và file JSON sau khi ghi ra đĩa (`dump` nguyên tử 9 chữ số thập phân, cấm `NaN/Inf`) đều được kiểm lại bằng validator hình học vector độc lập (broad-phase AABB thật có bán kính + narrow-phase Shapely, khớp phép xoay cứng bằng số phức, điểm **strict**: 1 lỗi bất kỳ ⇒ `n = 0`).

## Kết quả thực nghiệm (Kaggle CPU 4 vCPU Xeon 2,2 GHz, `--time 100`, ghép cặp AB/BA)

| Tập đánh giá | So sánh | Tổng `n` strict | Tổng `WA_strict` (mm²) | Thắng / Thua / Hòa | Hiệu suất vải TB | Hợp lệ / Timeout | RSS đỉnh |
|---|---|---:|---:|---:|---:|---:|---:|
| `holdout` (150 ca, E13) | `B0-fixed` → `C1` | 2.511 → **2.585** (+74) | 387,80M → **359,33M** (−7,3%) | 70 / 0 / 80 | — | 150/150 · 0 | 1.986 → 1.889 MB |
| `dev2` (60 ca, E15/E17/E19a) | `C1` → `C2` | 1.019 → **1.117** (+98, +9,6%) | 145,57M → **105,38M** (−27,6%) | 56 / 0 / 4 | 73,04% → **80,49%** | 60/60 · 0 | 1.733 → 312 MB |
| `holdout2` (152 ca, E20 — lần dùng đầu) | `C1` → `C2` | 2.661 → **2.900** (+239, +9,0%) | 369,52M → **276,03M** (−25,3%) | 143 / 0 / 9 (`p < 1e-40`) | 72,99% → **79,82%** (72,4–86,0%) | 152/152 · 0 (wall max 98,4 s) | 1.946 → 380 MB |
| `holdout3` (150 ca unseen, E24 — **kết quả âm, đã bác `n_cont=30`**) | `C2` → `C3` cũ (`4b161d5`) | 2.827 → 2.827 (+0) | 264,81M → 265,04M (+0,088%) | 9 / 9 / 132 | — | 150/150 · 0 | 325 → 428 MB |
| **`holdout2` (152 ca, E25 — đánh giá hồi quy ghép cặp)** | **`C2` (`b0b4f4a`) → `C3.1` (`927d572`)** | **2.900 → 2.904 (+4)** | **275,51M → 274,29M (−1,22M, −0,442%)** | **9 / 5 / 138 (`p = 0,424`)** | **79,86% → 79,95%** (72,4–87,8%) | **152/152 · 0** (med 97,86 s, max 99,39 s) | **381 → 474 MB** |

**Lưu ý diễn giải trung thực:**
- Xếp hạng chung của đề thi dựa trên **tổng `WA_strict` nhỏ nhất trước**; thời gian chạy chỉ dùng phá hòa khi tổng `WA` chênh `< 0,01 mm²` (thống kê phụ đối đầu từng ca theo `WA+time` ở `E25`: `133W/19L`, chênh trung vị thời gian `97,86 s` vs `97,99 s`).
- `E20` (`WA 276,03M`) và `E25` (`WA 275,51M`) là **hai lần chạy độc lập** của `C2` (cùng tổng `2.900` bộ nhưng phân bố theo từng ca khác nhau do tính ngẫu nhiên theo thời gian); tuyệt đối không lấy chéo hai baseline này để trừ nhau.
- Vì `holdout2` đã từng dùng ở `E20` và phép kiểm dấu `E25` cho `p = 0,424` (chỉ có 14/152 ca khác biệt về `n`), `E25` được phân loại là **đánh giá hồi quy ghép cặp có hướng cải thiện dương** (chưa đủ bằng chứng thống kê độc lập để tuyên bố vượt trội chắc chắn trên mọi phân phối mới). Mức giảm `WA_strict` là phần diện tích vải thừa trên tấm cố định của đề, không đồng nhất trực tiếp với phần trăm giảm chi phí mua vải thực tế của nhà máy.
- Tái xác minh độc lập toàn bộ 152 output `C3.1` ở `E25`: `152/152` hợp lệ strict, `0` lỗi, `0` timeout; `slp_rescue` cứu lũy kế **`+16` bộ / `0` thua** qua **602 lượt chạy Kaggle 100 s** (5 nhánh trên 60 ca `dev3` ở `E23a–d` + 150 ca `holdout3` ở `E24` + 152 ca `holdout2` ở `E25`). Nhật ký đầy đủ: [docs/05_DECISION_LOG.md](docs/05_DECISION_LOG.md).

## Cấu trúc

```
solver.py           CLI và điều phối chính (mặc định C3.1; dự phòng C1 raster/FFT + inc + rr)
sparrow_engine.py   engine C3.1: quy đổi knapsack->strip, wall_reclaim, mrr4+sym_dedup, leo thang có khung, HMAC/IPC
slp_rescue.py       nén hậu xử lý Trans-SLP / HiGHS float64 cứu đơn điệu các ca sát biên trong cửa sổ dự phòng
compact.py          nén vector chính xác và nhồi thêm bộ (đường B0-fixed)
validator.py        oracle hình học vector độc lập (strict + raw, broad-phase AABB thật)
checker.py          tương thích ngược (ủy quyền sang validator.py)
render.py           xuất SVG
run_batch.py        đánh giá hàng loạt, ghi CSV
benchmarks/         harness đo wall/RSS/strict, A/B xen kẽ AB/BA, splits cố định, Kaggle builder
tests/              bộ kiểm thử hồi quy, an toàn raster, deadline cứng và đối kháng biên
web/                web demo offline (server Python chuẩn + HTML/SVG an toàn XSS)
docs/               hồ sơ audit, kiến trúc, nghiên cứu, quyết định thực nghiệm và handoff
```

## Kê khai sử dụng AI & mã nguồn mở

Xem [AI_DISCLOSURE.md](AI_DISCLOSURE.md) và [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
