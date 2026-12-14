# 02 — Research matrix

Mức bằng chứng: **M** = metadata đã kiểm qua Crossref (14/12/2026: tiêu đề, tạp chí, năm, tập/số/trang khớp);
**A** = đã đọc abstract; **F** = đã đọc toàn văn. Hiện tất cả ở mức **M**, riêng R3 đã lên **F** (14/12/2026) — mọi nhận định về nội dung phương pháp dưới đây là
hiểu biết chung về các công trình này, **phải đọc toàn văn trước khi trích trong hồ sơ/slide**. Không dùng số liệu kết quả của paper.

## 1. Nguồn đã kiểm metadata

| # | Công trình | DOI | Kiểm |
|---|---|---|---|
| R1 | Bennell & Oliveira (2008), The geometry of nesting problems: A tutorial, EJOR 184(2):397–415 | 10.1016/j.ejor.2006.11.038 | M |
| R2 | Burke, Hellier, Kendall, Whitwell (2006), A New Bottom-Left-Fill Heuristic Algorithm for the 2D Irregular Packing Problem, Operations Research 54(3):587–601 | 10.1287/opre.1060.0293 | M |
| R3 | Umetani & Murakami (2022), Coordinate descent heuristics for the irregular strip packing problem of rasterized shapes, EJOR 303(3):1009–1026 (preprint arXiv 2104.04525) | 10.1016/j.ejor.2022.03.034 | M, A, **F** (đọc toàn văn bản arXiv 14/12/2026). Nội dung đã kiểm: (1) GCDH (Alg.1) giảm L theo r_dec=0.02 khi khả thi, tăng r_inc=0.005 khi không, mỗi bước giải OMP; (2) OMP = GLS (Alg.4, k_max=200) bọc CDH (Alg.3): hàm phạt chồng lấn có trọng số α_ij, khởi 1.0, cập nhật α_ij += f_ij/max f; f_ij = min(độ xuyên ngang, độ xuyên dọc) đọc từ NFP dạng double scanline; (3) NeighborSearch (Alg.2): đổi hướng o'_k rồi line search luân phiên ngang/dọc tới khi không giảm; nếu có vị trí không chồng thì lấy vị trí trái nhất; chỉ xét các t ở mép dải + góc NFP (FAST corner) để giảm chi phí; fast local search bật/tắt lân cận theo mảnh; (4) Construct (Alg.5): NFDH theo bbox rồi Compact = line search trái/xuống không chồng. Khác bài toán ta: R3 là strip packing (min L, tất cả mảnh), ta là L cố định + tối đa số bộ hoàn chỉnh → chỉ kế thừa được dạng 'chèn thêm 1 bộ có chồng lấn rồi GLS khử chồng' và Compact trái/xuống; chưa thực nghiệm |
| R4 | Imamichi, Yagiura, Nagamochi (2009), An iterated local search algorithm based on nonlinear programming for the irregular strip packing problem, Discrete Optimization 6(4):345–361 | 10.1016/j.disopt.2009.04.002 | M |
| R5 | Umetani et al. (2009), Solving the irregular strip packing problem via guided local search for overlap minimization, ITOR 16(6):661–683 | 10.1111/j.1475-3995.2009.00707.x | M |
| R6 | Egeblad, Nielsen, Odgaard (2007), Fast neighborhood search for two- and three-dimensional nesting problems, EJOR 183(3):1249–1266 | 10.1016/j.ejor.2005.11.063 | M |
| R7 | Elkeran (2013), A new approach for sheet nesting problem using guided cuckoo search and pairwise clustering, EJOR 231(3):757–769 | 10.1016/j.ejor.2013.06.020 | M |
| R8 | Oliveira, Gomes, Ferreira (2000), TOPOS – A new constructive algorithm for nesting problems, OR Spektrum 22(2):263–284 | 10.1007/s002910050105 | M |
| R9 | Schrimpf, Schneider, Stamm-Wilbrandt, Dueck (2000), Record Breaking Optimization Results Using the Ruin and Recreate Principle, J. Comput. Phys. 159(2):139–171 | 10.1006/jcph.1999.6413 | M (Crossref 14/12/2026; abstract chưa lấy được). Dùng nguyên lý: gỡ một phần lời giải rồi dựng lại, nhận nếu tốt hơn — E11 |
| R10 | Gardeyn, Vanden Berghe, Wauters (2025), An open-source heuristic to reboot 2D nesting research (sparrow), arXiv 2509.13329; cùng nhóm: Decoupling Geometry from Optimization in 2D Irregular C&P Problems: an Open-Source Collision Detection Engine (jagua-rs), arXiv 2508.08341 | arXiv 2509.13329 / 2508.08341 | M (abstract + bảng kết quả qua tìm kiếm 14/12/2026). Mã: github.com/JeroenGar/sparrow (MIT), jagua-rs (MPL-2.0), wrapper Python spyrrow 0.10.0 (MIT, PyPI, có wheel manylinux cp310–313). Báo cáo SOTA strip packing bất quy tắc (vd TROUSERS 92,62%). Dùng ở E15: quy đổi knapsack → chuỗi strip packing quyết định |

Lưu ý sửa hồ sơ: `thuyet-minh.md` ghi TOPOS ở "OR Spectrum"; Crossref ghi "OR Spektrum" (tên cũ của tạp chí); DOI Egeblad là `…2005.11.063`.

## 2. Ma trận áp dụng (đánh giá ban đầu, chờ profiling E00/E01)

| Hướng | Nguồn | Biểu diễn | Xoay tự do | Lõm | Tròn | Áp dụng cho tấm cố định + bộ hoàn chỉnh | Công sức | Rủi ro | Lợi ích kỳ vọng (giả thuyết) | Quyết định |
|---|---|---|---|---|---|---|---|---|---|---|
| Raster + FFT BLF (baseline) | R1 (raster), R2 (BLF) | lưới 3–4 mm | góc rời rạc | có | có (đã sửa P0) | đang dùng | — | khe dư do raster bảo thủ | — | **giữ làm nền** |
| Coarse-to-fine raster / đổi res | R3 | lưới mịn hơn + line search | rời rạc | có | có | trực tiếp | thấp–TB | RAM/thời gian FFT tăng | lấp khe dư → +bộ ở cuối tấm | **E01 — ưu tiên** |
| Thêm góc (MRR, cạnh bao lồi, ±δ) | R1, thực hành chung | không đổi | rời rạc dày hơn | có | — | trực tiếp | thấp | tăng chi phí tiền xử lý tuyến tính theo số góc | khớp mảnh tốt hơn | **E02 — ưu tiên** |
| Nén vector + chèn bộ | (có sẵn trong B0) | vector | không | có | có | đang dùng | thấp | chỉ giảm chiều dài, không thêm bộ | đo xem có thêm n không | **E03 — đo trước khi đầu tư** |
| Overlap minimization + ILS/GLS (cố định K bộ) | R4, R5, R6 | vector / penetration depth | có thể liên tục | có | cần phân tích riêng | phải chuyển "strip length" → "K bộ có khả thi không" trên tấm cố định | cao | không hội tụ hợp lệ trước hạn → phải có fallback | nâng trần: thêm 1 bộ ở instance gần cận | **E05 — chỉ sau E01–E03** |
| Pairwise clustering / motif | R7 | cặp mảnh ghép sẵn | — | có | — | hợp với bộ lặp nhiều lần | TB | cặp tốt ở chỗ này xấu ở chỗ khác | giảm khoảng trống giữa cặp mảnh bổ sung | **E04 — tùy kết quả E02** |
| Tiêu chí tiếp xúc / TOPOS | R8 | vector | rời rạc | có | — | ý tưởng chấm điểm vị trí | thấp | đã có β·tiếp xúc trong B0 | tinh chỉnh hàm điểm | gộp vào E02 |
| NFP/IFP vector BLF | R1, R2 | Minkowski | phải tính lại mỗi cặp góc | cần xử lý lõm/lỗ | xấp xỉ | được nhưng tốn tiền xử lý | cao | thư viện/giấy phép, độ bền số học | vị trí tiếp xúc chính xác | **E06 — chỉ prototype nếu E01 cho thấy raster là nút thắt** |
| ML chọn chiến lược | — | đặc trưng input | — | — | — | chỉ làm scheduler | TB | overfit 1000 file train cùng họ | chưa có cơ sở | **E07 — sau cùng, chỉ nếu hơn scheduler thường** |

## 3. Giấy phép
- Phụ thuộc hiện tại: NumPy, SciPy, Shapely (BSD-3-Clause). Không sao chép mã từ repo bên thứ ba khi chưa kiểm giấy phép.
- Nếu dùng mã tham khảo của R3 (nếu tác giả công bố) phải kiểm license trước.

## 4. Việc nghiên cứu tiếp
1. Đọc toàn văn R3 (sát nền raster nhất) và R4/R5 (khung overlap-minimization) → nâng mức bằng chứng lên F, ghi lại phần kế thừa cụ thể.
2. Chọn tối đa 2–3 hướng theo profiling E00/E01 (xem `03_EXPERIMENT_PROTOCOL.md`).
