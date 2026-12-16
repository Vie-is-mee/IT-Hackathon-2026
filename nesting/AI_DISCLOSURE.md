# Kê khai sử dụng công cụ AI và mã nguồn mở (Điều 9 & Điều 10 Thể lệ)

> Đội cần điền lại theo mẫu chính thức mà ban tổ chức công bố trên fanpage trước khi nộp.

## 1. Công cụ AI hỗ trợ phát triển

| Công cụ | Phạm vi | Mục đích |
|---|---|---|
| Claude Code (Anthropic, model Claude Opus 5.5) | Sinh mã nguồn solver ban đầu, checker, nén vector, web demo; bản nháp README và thuyết minh | Hỗ trợ lập trình và soạn tài liệu |
| Claude Code (Anthropic, model Claude Opus 5.5), phiên 14–15/12/2026 | Audit mã; viết `validator.py`, `tests/`, `benchmarks/`; sửa raster hình tròn, deadline/incumbent, `run_inc`, `ruin_recreate`, tích hợp bước đầu `sparrow_engine.py`; tài liệu `docs/00`–`07` | Kiểm tra tính đúng, đo lường, nghiên cứu & tích hợp |
| Antigravity (Google DeepMind, Gemini), phiên 16/12/2026 | Phân tích A/B E15/E17/E18/E19/E20; gia cố `sparrow_engine.py` (leo thang có khung chống overshoot/mật độ thấp, căn tâm `float64`, thu hồi đệm mép vải `wall_reclaim`, kiểm biên tròn/góc chéo); viết `tests/test_sparrow_hardening.py`; vá XSS/offline web demo; cập nhật tài liệu | Audit đối kháng, tối ưu hình học, xác nhận thực nghiệm trên `holdout2` |
| ChatGPT (OpenAI; phiên bản do đội điền) | Đọc snapshot và soạn master prompt chỉ đạo (đội tự khai báo chi tiết) | Lập kế hoạch |

Mọi lời giải được kiểm bằng validator hình học vector độc lập của đội (`validator.py`, mô phỏng đúng quy tắc trong đề, không phải checker chính thức của BTC).
Phần đội đã tự đọc/hiểu từng file: (đội điền — không ghi "toàn bộ" khi chưa có người review từng file). Sản phẩm **không** gọi mô hình AI hay truy cập mạng khi solver chạy.

## 2. Thư viện & mã nguồn mở bên thứ ba (Điều 9)

| Thư viện / Dự án | Phiên bản | Giấy phép | Vai trò & cách dùng |
|---|---|---|---|
| NumPy | ≥ 1.26 | BSD-3-Clause | Tính toán mảng, đường dự phòng `C1` và validator |
| SciPy | ≥ 1.11 | BSD-3-Clause | Tương quan FFT và phép giãn nhị phân cho đường dự phòng `C1` |
| Shapely (GEOS) | ≥ 2.0 | BSD-3-Clause | Hình học vector, khoảng cách chính xác cho `validator.py`, MRR và nén vector |
| **spyrrow** (wrapper Python cho **sparrow**) | 0.10.0 | **MIT** | Gọi thuật toán tối ưu strip packing 2D `sparrow` (Gardeyn, Vanden Berghe, Wauters 2025, arXiv:2509.13329) làm bộ giải dải lõi trong `sparrow_engine.py` |
| **jagua-rs** (đóng gói sẵn trong `spyrrow`) | — | **MPL-2.0** | Động cơ phát hiện va chạm 2D bất quy tắc (arXiv:2508.08341), dùng nguyên dạng không chỉnh sửa |

## 3. Phần đóng góp tự xây dựng của đội
- Quy đổi bài toán knapsack tối đa bộ hoàn chỉnh trên tấm vải cố định sang chuỗi bài toán quyết định strip packing có **leo thang khung chống overshoot & tự lùi mật độ thấp** (`sparrow_engine.py`).
- Kỹ thuật **thu hồi đệm mép vải (`wall_reclaim`)**: phát hiện và bù khoản đệm `2 × sep` của `jagua-rs` ở 4 biên (`H_eff = W + 2·sep − 0,004`, kiểm độ rộng thật `real_span`, tịnh tiến cứng bảo toàn khoảng cách về gốc).
- Chính sách chọn góc **`mrr4` + tự mở góc tự do cho mảnh chỉ lọt góc chéo**, căn tâm `float64` chống mất chính xác `f32`, xử lý hình tròn ngoại tiếp và cơ chế fallback tức thì sang đường thuần Python `C1`.
- Bộ giải dự phòng thuần Python **`C1`** (raster bảo thủ đã sửa hình tròn + FFT BLF + nén chính xác từng mảnh khi đặt + ruin & recreate đuôi, kiến trúc đa tiến trình anytime có hard deadline).
- **Validator độc lập (`validator.py`)**, bộ **145 test hồi quy & đối kháng** (`tests/`), **benchmark harness strict** (`benchmarks/`) và **web demo offline** (`web/`).
