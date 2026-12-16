# Giác sơ đồ cắt vải: IT Hackathon 2026 (vòng loại)

Solver cho bài toán xếp rập 2D bất quy tắc (irregular nesting): xếp tối đa số **bộ rập hoàn chỉnh** lên tấm vải `6000 × 1500 mm`, xoay tự do (không lật/không scale), khe cắt Euclid giữa mọi cặp mảnh `≥ 1 mm` (chạm mép vải được phép), giới hạn `≤ 120 s`/bộ test. Repo gồm solver hai tầng (mặc định **`C2`** dựa trên lõi `sparrow` + dự phòng **`C1`** raster/FFT nén chính xác), validator hình học vector độc lập và web demo xem sơ đồ cắt.

## Cài đặt

Cần Python 3.10 trở lên.

```bash
pip install -r requirements.txt
```

> Nếu môi trường chấm không cài được gói `spyrrow` (wheel Rust/Python), solver tự động phát hiện trong `< 1 ms` và chuyển sang đường dự phòng thuần Python **`C1`** (chỉ cần `numpy`, `scipy`, `shapely`).

Dữ liệu huấn luyện của ban tổ chức:

```bash
git clone https://github.com/miqua2308/ITHackathon.git ../data/ITHackathon
```

## Chạy

| Mục đích | Lệnh |
|---|---|
| Giải một bộ test (mặc định `C2`) | `python solver.py input.json output.json --time 100 -v` |
| Chạy đường dự phòng `C1` (raster + nén chính xác) | `python solver.py input.json output.json --time 100 --override '{"engine": "raster"}'` |
| Tái lập bản `B0-fixed` | `python solver.py input.json output.json --time 100 --override '{"engine": "raster", "inc": false, "rr": false}'` |
| Kiểm tra lời giải (validator độc lập strict) | `python validator.py input.json output.json` |
| Vẽ SVG | `python render.py input.json output.json out.svg` |
| Chạy kiểm thử hồi quy & đối kháng | `python -m pytest -q` |
| Web demo (chạy hoàn toàn offline) | `python web/server.py`, sau đó mở `http://localhost:8000` |

`--time` là ngân sách **end-to-end** tính từ lúc tiến trình khởi động (mặc định `100 s`, chừa biên an toàn ~20 s so với giới hạn cứng `120 s` của đề). Dùng `--workers` để chỉ định số luồng/tiến trình nếu cần.

## Kiến trúc & thuật toán (`C2`)

1. **Quy đổi bài toán knapsack → chuỗi bài toán quyết định strip packing ([sparrow_engine.py](sparrow_engine.py)).** Với số bộ `n`, giải bài toán xếp dải cao `W`, `demand = n × quantity` bằng lõi nguồn mở `sparrow` (MIT, Gardeyn et al. 2025) / `jagua-rs` (MPL-2.0) qua `spyrrow 0.10.0`.
2. **Đóng góp kỹ thuật của đội trên lõi `sparrow`:**
   - **Thu hồi đệm mép vải (`wall_reclaim`):** `jagua-rs` tự chừa khoảng cách `sep` ở cả 4 mép biên (gây hao `2·sep` trên cả `W` và `L`), trong khi đề cho phép chạm mép vải. Solver chạy dải cao `H_eff = W + 2·sep − 0,004`, kiểm độ rộng thật `real_span ≤ (L, W)` trực tiếp trên luồng `ProgressQueue`, rồi tịnh tiến cứng toàn bộ bố cục về sát `(0, 0)` (bảo toàn 100% khoảng cách cặp và phép xoay cứng).
   - **Chọn góc xoay `mrr4` có kiểm tra lọt biên:** 4 góc vuông quanh hình chữ nhật bao xoay nhỏ nhất (MRR) giúp tăng mật độ mạnh so với xoay tự do thuần; mảnh nào không có góc `mrr4` vừa tấm `L × W` (vd. mảnh chỉ lọt góc chéo 45°) được tự động mở sang xoay tự do.
   - **Chống mất chính xác `f32` & kiểm biên an toàn:** đưa đa giác về tâm `(0, 0)` ở `float64` trước khi nạp vào `jagua-rs` (`f32`) để miễn nhiễm với tọa độ gốc lệch `±10⁶ mm`; biên độ khe `sep = 1,005 mm` kết hợp `narrow_concavity_cutoff = (0,01, 0,01)`; hình tròn dùng 64-giác ngoại tiếp (nếu `r` sát `W/2` khiến đa giác ngoại tiếp `> W` thì nhường ngay sang `C1`).
   - **Leo thang có khung chống overshoot (`bracketed escalation`):** thăm dò `n_start = 0,5·UB` có giới hạn thời gian và tự lùi khi mật độ thấp; các bước nhảy `⌊n·L/w⌋` có trần thời gian và thu hẹp khung / nhị phân `O(log)` nếu nhảy quá đà; cấp trọn ngân sách ở đúng biên `lo + 1`.
3. **Đường dự phòng thuần Python `C1` ([solver.py](solver.py), [compact.py](compact.py)).** Raster bảo thủ (mặt nạ tròn chính xác + `safe_quad_segs`) + tương quan FFT BLF + nén chính xác từng mảnh ngay khi đặt (`Packer.run_inc`, Umetani & Murakami 2022) + `ruin_recreate` đuôi (Schrimpf et al. 2000), đa tiến trình `Process + Queue` có checkpoint và dừng cứng.
4. **Kiểm chứng bắt buộc ([validator.py](validator.py)).** Mọi nghiệm ứng viên và file JSON sau khi ghi ra đĩa (`dump` nguyên tử 9 chữ số thập phân, cấm `NaN/Inf`) đều được kiểm lại bằng validator hình học vector độc lập (broad-phase AABB thật có bán kính + narrow-phase Shapely, khớp phép xoay cứng bằng số phức, điểm **strict**: 1 lỗi bất kỳ ⇒ `n = 0`).

## Kết quả thực nghiệm (Kaggle CPU 4 vCPU Xeon 2,2 GHz, `--time 100`, ghép cặp AB/BA)

| Tập đánh giá | So sánh | Tổng `n` strict | Tổng `WA_strict` (mm²) | Thắng / Thua / Hòa | Hiệu suất vải TB | Hợp lệ / Timeout | RSS đỉnh |
|---|---|---:|---:|---:|---:|---:|---:|
| `holdout` (150 ca, E13) | `B0-fixed` → `C1` | 2.511 → **2.585** (+74) | 387,80M → **359,33M** (−7,3%) | 70 / 0 / 80 | — | 150/150 · 0 | 1.986 → 1.889 MB |
| `dev2` (60 ca, E15/E17/E19a) | `C1` → `C2` | 1.019 → **1.117** (+98, +9,6%) | 145,57M → **105,38M** (−27,6%) | 56 / 0 / 4 | 73,04% → **80,49%** | 60/60 · 0 | 1.733 → 312 MB |
| **`holdout2` (152 ca, E20 — chạy 1 lần)** | **`C1` → `C2`** | **2.661 → 2.900 (+239, +9,0%)** | **369,52M → 276,03M (−25,3%)** | **143 / 0 / 9** (`p < 1e-40`) | **72,99% → 79,82%** (72,4–86,0%) | **152/152 · 0** (wall max 98,4 s) | **1.946 → 380 MB** (giảm 5,1×) |

Kiểm toán toàn bộ 152 output `C2` trên `holdout2`: `152/152` hợp lệ strict, khoảng cách cặp nhỏ nhất toàn cục `1,004097 mm` (gấp >4.000 lần `EPS = 1e-6`), biên tọa độ `x ∈ [0,0005, 5999,95]`, `y ∈ [0,0005, 1499,997]`. Nhật ký đầy đủ: [docs/05_DECISION_LOG.md](docs/05_DECISION_LOG.md).

## Cấu trúc

```
solver.py           CLI và điều phối chính (mặc định C2; dự phòng C1 raster/FFT + inc + rr)
sparrow_engine.py   engine C2: quy đổi knapsack->strip, wall_reclaim, mrr4, leo thang có khung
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

Xem [AI_DISCLOSURE.md](AI_DISCLOSURE.md).
