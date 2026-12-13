# 03 — Experiment protocol

## 1. Thước đo
- **Chính:** tổng `WA_strict` trên một suite cố định. `WA_strict = L·W` nếu thiếu file, parse lỗi, quá 120 s (hard timeout của harness),
  hoặc validator báo bất kỳ lỗi nào; ngược lại `L·W − n·A_set`. Hòa khi chênh < 0,01 mm² → so thời gian.
- Phụ (không dùng để chọn): `WA_raw` (bỏ bộ lỗi), tổng n, utilization, used length.
- Runtime: **wall-clock end-to-end của tiến trình** (gồm khởi động Python, spawn worker, ghi file), median / p95 / max; số timeout.
- Tài nguyên: RSS đỉnh của cả cây tiến trình (mẫu mỗi 0,1 s); số luồng = workers × 1 FFT thread.
- Báo per-instance Δn, win/tie/loss so với baseline cùng điều kiện; không so trung bình chỉ trên case thành công.
- Khoảng cách tới cận trên diện tích `U = floor(LW/A)`: chỉ là "bound gap", không gọi là optimality gap.

## 2. Bộ dữ liệu (`benchmarks/splits.json`, seed 20261214)
| Suite | Số file | Dùng để | Ghi chú |
|---|---|---|---|
| `legacy20` | 20 (0, 50, …, 950) | tái lập B0, hồi quy | đã dùng tune ở B0 → không phải held-out |
| `split:dev` | 60 | tune, ablation, successive halving | phân tầng theo (số mảnh, U), không gồm legacy20 |
| `split:holdout` | 150 | chỉ chạy khi ứng viên đã freeze | không xem để tune; fail thì tạo vòng validation mới |
| synthetic (`tests/`) | — | đúng/sai hình học, tròn, mảnh nhỏ, lõm, sát khe | dữ liệu train không có hình tròn |

Chưa làm: kiểm trùng "họ" đường viền giữa các split (fingerprint hình dạng chuẩn hóa) — cần trước khi kết luận trên holdout.

## 3. Điều kiện so sánh
Cùng máy, cùng `--workers`, cùng `--time`, cùng suite, cùng seed (seed worker = 1000 + wid, không phụ thuộc tên file), máy không chạy
việc nặng khác. Laptop hiện tại: 4 worker (4 nhân vật lý). Không so 60 s với 115 s rồi gọi là cải tiến thuật toán.
Lưu ý: từ P0, `--time` là ngân sách end-to-end; B0 tính từ lúc gọi `solve` và có thể cộng 15 s ⇒ cùng `--time`, B0 có nhiều thời gian
tìm kiếm hơn một chút. Ghi rõ khi so.

## 4. Quy trình mỗi thí nghiệm
ID · giả thuyết · biến độc lập · biến kiểm soát · seed · ngân sách · kiểu thất bại dự kiến · thước đo · tiêu chí đạt · rollback.
Chạy: smoke (legacy20 hoặc 8–12 file dev) → nếu không tệ hơn, dev 60 → top 1–3 cấu hình mới chạy rộng hơn.
Lệnh: `python benchmarks/run_bench.py --run-id <ID> --inputs split:dev --time 60 --workers 4 --note "<giả thuyết>"`.
Artifact: `results/runs/<ID>/{manifest.json, records.jsonl, outputs/, logs/, summary.json}` (manifest có sha256 mã nguồn solver).
Không ghi đè run cũ (resume theo record; muốn chạy lại thì dùng ID mới).

## 5. Gate chấp nhận
1. 0 invalid / 0 timeout trên suite đã chạy + toàn bộ test (`python -m pytest`).
2. Tổng `WA_strict` nhỏ hơn baseline cùng điều kiện, hoặc bằng (< 0,01) nhưng nhanh hơn; xem cả các case thua (tail risk).
3. Thay đổi chỉ giảm used length mà không tăng n: không promote, trừ khi chứng minh giúp bước thêm bộ.
4. Ghi vào `05_DECISION_LOG.md` cả kết quả âm.

## 6. Danh sách thí nghiệm (trạng thái ở `05`/`06`)
| ID | Giả thuyết | Biến | Tiêu chí |
|---|---|---|---|
| E00 | B0 tái lập được n trên legacy20; B0-fixed (P0) không làm giảm n | phiên bản mã | n từng case, runtime, RSS |
| E01 | Raster/FFT: res 3 vs 4, cửa sổ `back`, cache → nhiều lượt thử hơn / ít khe dư hơn | res, back | ΔWA_strict dev60 |
| E02 | Thêm góc (extra 4/8/12, cạnh bao lồi) + thứ tự xếp | n_extra, order | ΔWA_strict dev60, thời gian tiền xử lý |
| E03 | Compaction/insert có thực sự thêm bộ | bật/tắt improve, số pass | Δn so với không compact |
| E04 | Mục tiêu K = n_best + 1 với sửa cục bộ / motif | chiến lược | tỉ lệ +1 bộ |
| E05 | LNS/ILS vùng đuôi tấm | operator | time-to-(+1), ΔWA |
| E06 | NFP challenger (chỉ khi E01 chỉ ra raster là nút thắt) | — | — |
| E07 | Scheduler theo đặc trưng (heuristic trước ML) | — | — |
| E08 | Tăng tốc hot path đã profile | — | parity + ΔWA cùng thời gian |

## 7. Ngân sách tính toán
20 file × 60 s ≈ 21 phút; dev60 × 60 s ≈ 63 phút; holdout150 × 110 s ≈ 4,6 giờ (hỏi người dùng trước khi chạy run > 1 giờ).
Laptop chỉ ~1 GB RAM trống khi đo: tối đa 4 worker, không chạy hai benchmark song song.
