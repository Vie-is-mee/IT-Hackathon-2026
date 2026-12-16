# Kê khai sử dụng công cụ AI và mã nguồn mở (Điều 9 & Điều 10 Thể lệ)

> Đội cần điền lại theo mẫu chính thức mà ban tổ chức công bố trên fanpage trước khi nộp.

## 1. Công cụ AI hỗ trợ phát triển

| Công cụ | Phạm vi | Mục đích |
|---|---|---|
| Claude Code (Anthropic, model Claude Opus 5.5) | Sinh mã nguồn solver ban đầu, checker, nén vector, web demo; bản nháp README và thuyết minh | Hỗ trợ lập trình và soạn tài liệu |
| Claude Code (Anthropic, model Claude Opus 5.5), phiên 14–15/12/2026 | Audit mã; viết `validator.py`, `tests/`, `benchmarks/`; sửa raster hình tròn, deadline/incumbent, `run_inc`, `ruin_recreate`, tích hợp bước đầu `sparrow_engine.py`; tài liệu `docs/00`–`07` | Kiểm tra tính đúng, đo lường, nghiên cứu & tích hợp |
| Antigravity (Google DeepMind, Gemini), phiên 16/12/2026 | Phân tích A/B E15/E17/E18/E19/E20; gia cố `sparrow_engine.py` (leo thang có khung chống overshoot/mật độ thấp, căn tâm `float64`, thu hồi đệm mép vải `wall_reclaim`, kiểm biên tròn/góc chéo); viết `tests/test_sparrow_hardening.py`; vá XSS/offline web demo; cập nhật tài liệu | Audit đối kháng, tối ưu hình học, xác nhận thực nghiệm trên `holdout2` |
| Antigravity (Google DeepMind, Gemini) + OpenAI Codex CLI (phản biện lộ trình), phiên 16–17/12/2026 | Cứng hóa vòng đời `C2.1` (đồng hồ monotonic, IPC không chặn, `_BoundedValidator`, checkpoint HMAC-SHA256); khử đối xứng quay chính xác `Fraction` + KMP $O(k)$ (`sym_dedup`); nén hậu xử lý `Trans-SLP/HiGHS` (`slp_rescue.py`); 6 vòng audit đối kháng độc lập; chuỗi thí nghiệm Kaggle `E22–E25` trên `dev3`/`holdout3`/`holdout2` chốt `C3.1`; viết `tests/test_c21_lifecycle.py`, `tests/test_slp_rescue.py` | Cứng hóa an toàn hệ thống, tối ưu hậu xử lý LP và kiểm chứng thực nghiệm không overfit |
| ChatGPT (OpenAI; phiên bản do đội điền) | Đọc snapshot và soạn master prompt chỉ đạo (đội tự khai báo chi tiết) | Lập kế hoạch |

Mọi lời giải được kiểm bằng validator hình học vector độc lập của đội (`validator.py`, mô phỏng đúng quy tắc trong đề, không phải checker chính thức của BTC).
Phần đội đã tự đọc/hiểu từng file: (đội điền — không ghi "toàn bộ" khi chưa có người review từng file). Sản phẩm **không** gọi mô hình AI hay truy cập mạng khi solver chạy.

## 2. Thư viện & mã nguồn mở bên thứ ba (Điều 9)

| Thư viện / Dự án | Phiên bản | Giấy phép | Vai trò & cách dùng |
|---|---|---|---|
| NumPy | ≥ 1.26 | BSD-3-Clause | Tính toán mảng, đường dự phòng `C1` và validator |
| SciPy (gồm bộ giải LP **HiGHS**) | ≥ 1.11 | BSD-3-Clause (HiGHS: MIT) | Tương quan FFT & phép giãn nhị phân cho đường dự phòng `C1`, và `scipy.optimize.linprog(..., method="highs")` cho tầng nén hậu xử lý `Trans-SLP` trong `slp_rescue.py` |
| Shapely (GEOS) | ≥ 2.0 | BSD-3-Clause | Hình học vector, khoảng cách chính xác cho `validator.py`, MRR và nén vector |
| **spyrrow** (wrapper Python cho **sparrow**) | 0.10.0 | **MIT** | Gọi thuật toán tối ưu strip packing 2D `sparrow` (Gardeyn, Vanden Berghe, Wauters 2025, arXiv:2509.13329) làm bộ giải dải lõi trong `sparrow_engine.py` |
| **jagua-rs** (đóng gói sẵn trong `spyrrow`) | — | **MPL-2.0** | Động cơ phát hiện va chạm 2D bất quy tắc (arXiv:2508.08341), dùng nguyên dạng không chỉnh sửa |

## 3. Phần đóng góp tự xây dựng của đội
- Quy đổi bài toán knapsack tối đa bộ hoàn chỉnh trên tấm vải cố định sang chuỗi bài toán quyết định strip packing có **leo thang khung chống overshoot & tự lùi mật độ thấp** (`sparrow_engine.py`).
- Kỹ thuật **thu hồi đệm mép vải (`wall_reclaim`)**: phát hiện và bù khoản đệm `2 × sep` của `jagua-rs` ở 4 biên (`H_eff = W + 2·sep − 0,004`, kiểm độ rộng thật `real_span`, tịnh tiến cứng bảo toàn khoảng cách về gốc).
- Chính sách chọn góc **`mrr4` + khử đối xứng quay chính xác (`sym_dedup`, `fractions.Fraction` + KMP $O(k)$) + tự mở góc tự do cho mảnh chỉ lọt góc chéo**, căn tâm `float64` chống mất chính xác `f32`, xử lý hình tròn ngoại tiếp và cơ chế fallback tức thì sang đường thuần Python `C1`.
- Tầng nén hậu xử lý **Trans-SLP `float64` (`slp_rescue.py`)** chạy trong cửa sổ dự phòng nhàn rỗi cuối giờ (LP thưa HiGHS + `STRtree` thuần hộp bao theo lô + backtrack chọn lọc theo nút vi phạm + xác minh lại strict), cứu đơn điệu các ca biên sát nút (`+16` bộ / `0` thua qua 542 lượt chạy 100 s).
- Kiến trúc an toàn vòng đời **`C2.1`/`C3.1`**: đồng hồ `monotonic` thống nhất, IPC không chặn, `_BoundedValidator` cô lập + khởi động song song, rào cản `_is_fast_prep_safe`, và khôi phục checkpoint đĩa có xác thực **HMAC-SHA256**.
- Bộ giải dự phòng thuần Python **`C1`** (raster bảo thủ đã sửa hình tròn + FFT BLF + nén chính xác từng mảnh khi đặt + ruin & recreate đuôi, kiến trúc đa tiến trình anytime có hard deadline).
- **Validator độc lập (`validator.py`)**, bộ **176 test hồi quy & đối kháng** (`tests/`), **benchmark harness strict** (`benchmarks/`) và **web demo offline** (`web/`).
