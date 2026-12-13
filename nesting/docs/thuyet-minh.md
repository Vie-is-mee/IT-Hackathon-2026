# Thuyết minh đề tài: bản nháp để chép vào mẫu "01 - Hồ sơ đăng ký"

## A. Thông tin chung

- **A1. Tên nhóm:** (đội tự điền)
- **A2. Tên đề tài:**
  - Tiếng Việt: *Tối ưu giác sơ đồ cắt vải bằng xếp đa giác bất quy tắc có xoay tự do, kết hợp raster bảo thủ và nén hình học chính xác*
  - Tiếng Anh: *Irregular Nesting for Garment Marker Making with Free Rotation via Conservative Rasterization and Exact Geometric Compaction*
- **A3, A5:** thông tin nhóm trưởng và thành viên (đội tự điền).

## B1. Tổng quan tình hình nghiên cứu

Bài toán xếp hình bất quy tắc 2D (irregular nesting / strip packing) thuộc lớp NP-khó. Nó xuất hiện trong may mặc, da giày, cắt kim loại tấm và gỗ. Các hướng tiếp cận chính:

- **Biểu diễn hình học.**
  - *No-Fit Polygon* (NFP) mô tả chính xác vùng cấm giữa hai đa giác. Cách này chính xác nhưng tính toán phức tạp với đa giác lõm và tốn kém khi cho xoay tự do (Bennell & Oliveira, 2008).
  - *Raster/pixel* đơn giản, xử lý tốt đa giác lõm, nhưng có sai số biên.
  - *Phi-function* là hướng giải tích (Stoyan và cộng sự).
- **Heuristic dựng lời giải.**
  - Bottom-Left (BL) và Bottom-Left-Fill (BLF) (Burke và cộng sự, 2006).
  - Các tiêu chí tối đa tiếp xúc (TOPOS, Oliveira và cộng sự, 2000).
- **Tìm kiếm và tối ưu.**
  - Metaheuristic như GA, Simulated Annealing, Tabu Search trên thứ tự mảnh.
  - Hướng giảm chồng lấn rồi thu hẹp dải: GLS (Egeblad và cộng sự, 2007), ILS/2DNest (Imamichi, Yagiura, Nagamochi, 2009), GLS + Cuckoo Search (Elkeran, 2013).
  - Các công trình gần đây kết hợp học sâu và học tăng cường để chọn thứ tự hoặc góc xoay.
- **Trong nước:** doanh nghiệp may chủ yếu dùng phần mềm CAD thương mại như Gerber AccuMark, Lectra Diamino, Optitex. Chi phí bản quyền cao, giải thuật đóng, thường chỉ cho xoay theo bước rời rạc (0°/180° hoặc theo canh sợi). Nghiên cứu mở cho bài toán xoay tự do, khe dao cắt cố định và ràng buộc bộ hoàn chỉnh còn ít.

**Tồn tại:** NFP với xoay tự do rất tốn kém. Raster thuần thì có thể vi phạm khe 1 mm do sai số biên. Phần lớn công trình tối thiểu chiều dài dải, chứ không tối đa số bộ hoàn chỉnh trên tấm vải cố định như đề bài.

## B2. Ý tưởng khoa học, tính cấp thiết và tính mới

- **Cấp thiết:** chi phí vải chiếm khoảng 60–70% giá thành sản phẩm may. Chỉ cần tăng 1–2% hiệu suất sử dụng vải đã tiết kiệm đáng kể ở quy mô công nghiệp, như tại PPJ Group, đồng thời giảm rác thải dệt may.
- **Ý tưởng và tính mới:**
  1. **Raster bảo thủ có chứng minh.** Mỗi mảnh được nới thêm `g/2 + δ + h·√2/2`, với `h` là cỡ ô lưới. Nếu hai mặt nạ không chồng nhau thì khoảng cách thật giữa hai mảnh lớn hơn `g`. Nhờ vậy giữ được tốc độ của raster mà vẫn **đảm bảo 100% hợp lệ** trước checker vector.
  2. **Tìm vị trí bằng FFT.** Mọi vị trí khả thi của một mảnh ở mọi góc được tính trong một lần tương quan FFT, với phổ mặt nạ được lưu sẵn. Điểm của mỗi vị trí kết hợp Bottom-Left với độ dài tiếp xúc, cũng tính bằng FFT.
  3. **Nén hình học chính xác, rồi nhồi thêm bộ.** Bước này thu hồi phần khe dư do raster. Theo đo đạc, phần khe dư chiếm khoảng 5% diện tích. Phần vải giải phóng được dùng để xếp thêm bộ mới.
  4. **Ràng buộc bộ hoàn chỉnh.** Bộ nào không đủ mảnh bị gỡ ngay để trả lại chỗ. Mục tiêu là tối đa số bộ `n`, không phải tối thiểu chiều dài.
  5. **Đa khởi tạo song song** trên nhiều nhân CPU, luôn trả lời giải trong giới hạn 2 phút.

## B3. Kết quả nghiên cứu sơ khởi

Thử trên dữ liệu huấn luyện của ban tổ chức (6000 × 1500 mm, khe 1 mm). Mọi lời giải đều được kiểm bằng checker vector của nhóm, mô phỏng đúng quy tắc chấm.

Chạy trên **20 bộ** (mỗi file thứ 50 trong 1000 file, từ set_000000 đến set_000950), ngân sách 55–60 giây mỗi bộ, máy 16 nhân CPU, 24 GB RAM:

- **20/20 lời giải hợp lệ** trước checker vector (0 vi phạm khe 1 mm, 0 mảnh ra ngoài vải).
- Tỉ lệ sử dụng vải trung bình **70.2%** (thấp nhất 63.6%, cao nhất 74.2%).
- Thời gian chạy tối đa 56 giây, dưới giới hạn 120 giây.

| Bộ test | Số bộ n | Cận trên ⌊L·W/A⌋ | Tỉ lệ sử dụng vải | Thời gian (s) |
|---|---|---|---|---|
| set_000000 | 26 | 35 | 72.5% | 41 |
| set_000050 | 16 | 23 | 67.9% | 41 |
| set_000100 | 15 | 21 | 71.3% | 48 |
| set_000150 | 7 | 10 | 64.8% | 48 |
| set_000200 | 18 | 24 | 72.0% | 55 |
| set_000250 | 31 | 42 | 73.8% | 56 |
| set_000300 | 16 | 21 | 73.1% | 56 |
| set_000350 | 8 | 12 | 66.3% | 56 |
| set_000400 | 27 | 36 | 73.1% | 56 |
| set_000450 | 24 | 36 | 66.0% | 56 |
| set_000500 | 9 | 12 | 70.0% | 56 |
| set_000550 | 9 | 12 | 72.1% | 56 |
| set_000600 | 27 | 37 | 72.8% | 56 |
| set_000650 | 14 | 18 | 74.2% | 56 |
| set_000700 | 24 | 34 | 68.6% | 56 |
| set_000750 | 7 | 11 | 63.6% | 53 |
| set_000800 | 12 | 17 | 68.2% | 56 |
| set_000850 | 12 | 16 | 71.4% | 56 |
| set_000900 | 15 | 20 | 73.3% | 56 |
| set_000950 | 20 | 28 | 69.5% | 56 |

Cận trên là số bộ nếu không có chút vải thừa nào, nên không thể đạt tới. Kết quả chi tiết ở `results/batch.csv`, lời giải ở `results/solutions/`.

Quá trình cải tiến trên một số bộ test:

| Phiên bản | set_000000 | set_000003 |
|---|---|---|
| BLF xếp toàn bộ mảnh lớn trước | 10 bộ (27,9%) | 4 bộ (19,5%) |
| BLF theo từng bộ | 25 bộ (69,7%) | 14 bộ (68,1%) |
| + nén vector và nhồi thêm bộ | **26 bộ (72,5%)** | **15 bộ (73,0%)** |

## B4. Tài liệu tham khảo

1. Bennell, J. A., & Oliveira, J. F. (2008). The geometry of nesting problems: A tutorial. *European Journal of Operational Research*, 184(2), 397–415.
2. Burke, E. K., Hellier, R. S. R., Kendall, G., & Whitwell, G. (2006). A new bottom-left-fill heuristic algorithm for the two-dimensional irregular packing problem. *Operations Research*, 54(3), 587–601.
3. Egeblad, J., Nielsen, B. K., & Odgaard, A. (2007). Fast neighborhood search for two- and three-dimensional nesting problems. *European Journal of Operational Research*, 183(3), 1249–1266.
4. Imamichi, T., Yagiura, M., & Nagamochi, H. (2009). An iterated local search algorithm based on nonlinear programming for the irregular strip packing problem. *Discrete Optimization*, 6(4), 345–361.
5. Elkeran, A. (2013). A new approach for sheet nesting problem using guided cuckoo search and pairwise clustering. *European Journal of Operational Research*, 231(3), 757–769.
6. Oliveira, J. F., Gomes, A. M., & Ferreira, J. S. (2000). TOPOS: A new constructive algorithm for nesting problems. *OR Spectrum*, 22(2), 263–284.
7. Gillies, S. và cộng sự. Shapely: manipulation and analysis of geometric objects. https://github.com/shapely/shapely

> Trước khi nộp, đội nên tự kiểm tra lại thông tin trích dẫn (số trang, năm).

## B5. Kế hoạch và phương pháp

**B5.1 Mục tiêu.** Xây dựng solver trả lời giải hợp lệ 100% trong 2 phút cho mỗi bộ test, tối đa số bộ hoàn chỉnh, kèm công cụ kiểm tra và trực quan hóa phục vụ thực tế sản xuất.

**Nội dung 1: Phân tích dữ liệu và xây dựng checker**
- *Mục tiêu:* có công cụ đánh giá đúng quy tắc chấm.
- *Phương pháp:* thống kê 1000 bộ huấn luyện về số mảnh, số đỉnh và cận trên `⌊L·W / A_bộ⌋`. Checker khớp phép xoay cứng bằng số phức, kiểm tra nằm trong vải và khoảng cách bằng hình học vector (Shapely) với ε = 10⁻⁶.

**Nội dung 2: Thuật toán xếp và nén**
- *Mục tiêu:* tăng tỉ lệ sử dụng vải.
- *Phương pháp:* raster bảo thủ, BLF có điểm tiếp xúc tính bằng FFT, đa khởi tạo, nén vector và nhồi thêm bộ. Đánh giá bằng tỉ lệ sử dụng và khoảng cách tới cận trên trên tập mẫu.

**Nội dung 3: Website trực quan hóa**
- *Mục tiêu:* người làm kỹ thuật giác sơ đồ tải đề, chạy, xem sơ đồ và tải kết quả.
- *Phương pháp:* server Python và giao diện HTML/SVG.

**Nội dung 4 (hướng phát triển):**
- Thay bước dựng lời giải bằng tìm kiếm cục bộ dạng giảm chồng lấn (GLS/ILS) cho phần cuối tấm.
- Thử góc xoay liên tục bằng tối ưu cục bộ.
- Viết lại phần lõi bằng C++ hoặc Numba để tăng số lượt thử.

## B6. Sản phẩm của đề tài

- 01 chương trình solver (Python) kèm checker và công cụ đánh giá hàng loạt.
- 01 website trực quan hóa và kiểm tra sơ đồ cắt.
- 01 báo cáo kết quả thực nghiệm trên dữ liệu huấn luyện.
