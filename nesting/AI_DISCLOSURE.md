# Kê khai sử dụng công cụ AI (Điều 10 Thể lệ)

> Đội cần điền lại theo mẫu chính thức mà ban tổ chức công bố trên fanpage.

| Công cụ | Phạm vi | Mục đích |
|---|---|---|
| Claude Code (Anthropic, model Claude Opus 5.5) | Sinh mã nguồn solver, checker, nén vector, web demo; bản nháp README và thuyết minh | Hỗ trợ lập trình và soạn tài liệu |
| Claude Code (Anthropic, model Claude Opus 5.5), phiên 14/12/2026 | Audit mã; viết `validator.py`, `tests/`, `benchmarks/`; sửa raster hình tròn, deadline/incumbent trong `solver.py`, `compact.py`; tài liệu `docs/00`–`06` | Kiểm tra tính đúng, đo lường, tài liệu kỹ thuật |
| ChatGPT (OpenAI; phiên bản do đội điền) | Đọc snapshot và soạn master prompt chỉ đạo (đội tự khai báo chi tiết) | Lập kế hoạch |

Mọi lời giải được kiểm bằng validator hình học vector của đội (`validator.py`, mô phỏng quy tắc trong đề, không phải checker chính thức).
Phần đội đã tự đọc/hiểu từng file: (đội điền — không ghi "toàn bộ" khi chưa có người review từng file). Sản phẩm không dùng mô hình AI khi chạy: solver là thuật toán hình học và heuristic tất định, có thêm phần ngẫu nhiên với seed cố định.

## Thư viện bên thứ ba

| Thư viện | Giấy phép |
|---|---|
| NumPy | BSD-3-Clause |
| SciPy | BSD-3-Clause |
| Shapely | BSD-3-Clause |
