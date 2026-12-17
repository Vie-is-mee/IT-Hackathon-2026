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
- **Ý tưởng và tính mới (hệ thống 2 tầng `C3.1` + dự phòng `C1`):**
  1. **Quy đổi bài toán knapsack hoàn chỉnh → chuỗi quyết định strip packing có leo thang khung (`bracketed escalation`).** Sử dụng lõi xếp dải bất quy tắc mã nguồn mở `sparrow` (MIT) / `jagua-rs` (MPL-2.0) (Gardeyn et al., 2025) cho từng mức `n`, leo thang thích nghi từ `0,5·UB` với cơ chế tự lùi khi mật độ tối đa thấp và thu hẹp khung nhị phân `O(log)` khi bước nhảy vượt quá nghiệm tối ưu, đảm bảo không mất `n` trung gian.
  2. **Thu hồi đệm mép vải (`wall_reclaim`) và căn chỉnh độ chính xác `float64`.** Phát hiện lõi `jagua-rs` nới khoảng cách `sep` cả với 4 mép biên (gây hao `2·sep` theo cả `W` và `L` dù đề cho phép chạm mép vải); solver cấp dải cao `H_eff = W + 2·sep − 0,004`, kiểm độ rộng thật `real_span ≤ (L, W)` ngay trên luồng tiến trình và tịnh tiến cứng toàn bộ bố cục về gốc `(0, 0)`. Đồng thời căn tâm đa giác ở `float64` để miễn nhiễm với sai số `f32` khi tọa độ gốc lệch `±10⁶ mm`.
  3. **Chính sách góc `mrr4` thích nghi + khử đối xứng quay chính xác (`sym_dedup`).** 4 góc vuông quanh hình chữ nhật bao xoay nhỏ nhất (MRR) vượt trội xoay tự do thuần trên dữ liệu thực (+36 bộ / 60 ca `dev2`, 29 thắng / 0 thua), kết hợp khử góc dư thừa đối với các mảnh có đối xứng quay chính xác 90°/180° dùng số hữu tỉ `fractions.Fraction` và thuật toán KMP tuyến tính $O(k)$ (sai số 0, không tác dụng phụ trên ca bất đối xứng), và tự động mở sang xoay tự do với mảnh chỉ lọt góc chéo.
  4. **Nén hậu xử lý `Trans-SLP / HiGHS` `float64` (`slp_rescue.py`) cứu các ca sát biên.** Khi lượt biên `n = lo + 1` kết thúc sát ngưỡng (`L < real_span_x ≤ L + 45 mm`), tận dụng cửa sổ dự phòng cuối giờ (`97,55→99,35 s`) để giải quy hoạch tuyến tính tuần tự tịnh tiến thưa bằng SciPy HiGHS kết hợp `STRtree` thuần hộp bao theo lô, backtrack chọn lọc và xác minh lại strict — cứu nội bộ lũy kế **`+20` ca (`slp_rescue_ok`) / `0` thua quan sát** qua **812 lượt chạy Kaggle 100 s** *(không phải 812 ca độc lập vì `E23a–d` lặp 5 nhánh trên cùng 60 ca `dev3`; gồm `602` ở `E23a–d/E24/E25` + `60` ở `ablation60` + `150` ở `holdout4`)*.
  5. **Bộ giải lai hình học thuần túy (`geometric_solver.py`), đường dự phòng `C1` và kiểm soát vòng đời/HMAC cứng.** Các ca đơn loại có cấu trúc (hình tròn đồng nhất `r = 750 mm` đạt `3` bộ tối ưu trong `0,021 s`, hình chữ nhật, đa giác sát biên `exact-fit`) được giải nhanh bằng giải tích (thoát trước khi `import` trên `1.000/1.000` tệp `train`). Nếu thiếu `spyrrow` hoặc gặp ca vượt `3.000` mảnh, chuyển tức thì (`< 1 ms`) sang `C1` (`inc + rr`). Toàn bộ vòng đời dùng đồng hồ `monotonic`, IPC không chặn, `_BoundedValidator` khởi động song song, checkpoint đĩa xác thực **HMAC-SHA256**, và validator vector độc lập 2 chế độ (`validator.py`, điểm **strict**) đảm bảo dừng cứng dưới 120 giây.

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

Cận trên là số bộ nếu không có chút vải thừa nào, nên không thể đạt tới. Kết quả chi tiết bản `B0` ở `results/batch.csv`, lời giải ở `results/solutions/`.

### Kết quả kiểm chứng trên tập giữ riêng (held-out) sau các vòng cải tiến `B0 → C1 → C2 → C3.1`
Đo trên Kaggle CPU đồng nhất (Intel Xeon 2,2 GHz, 4 vCPU, `--time 100` end-to-end, ghép cặp xen kẽ AB/BA, chấm **strict** bằng `validator.py` độc lập):

| Thí nghiệm / Tập kiểm chứng | So sánh | Tổng số bộ `n` | Tổng `WA_strict` (mm²) | Thắng / Thua / Hòa | Hiệu suất vải TB | Hợp lệ / Timeout | Wall max / RSS đỉnh |
|---|---|---:|---:|---:|---:|---:|---:|
| E13 · `holdout` (150 ca) | `B0-fixed` → `C1` (`inc+rr`) | 2.511 → **2.585** (+74) | 387,80M → **359,33M** (−7,3%) | 70 / 0 / 80 | — | 150/150 · 0 | 98,0 s / 1.889 MB |
| E15/E17/E19a · `dev2` (60 ca) | `C1` → `C2` (`sparrow v2_geom`) | 1.019 → **1.117** (+98, +9,6%) | 145,57M → **105,38M** (−27,6%) | 56 / 0 / 4 | 73,04% → **80,49%** | 60/60 · 0 | 98,2 s / 312 MB |
| E20 · `holdout2` (152 ca, lần dùng đầu) | `C1` → `C2` | 2.661 → **2.900** (+239, +9,0%) | 369,52M → **276,03M** (−25,3%) | 143 / 0 / 9 (`p < 1e-40`) | 72,99% → **79,82%** (72,4–86,0%) | 152/152 · 0 | 98,4 s / 380 MB |
| E24 · `holdout3` (150 ca unseen — kết quả âm, bác `n_cont=30`) | `C2` → `C3` cũ (`4b161d5`) | 2.827 → 2.827 (+0) | 264,81M → 265,04M (+0,088%) | 9 / 9 / 132 | — | 150/150 · 0 | 99,1 s / 428 MB |
| **E25 · `holdout2` (152 ca, hồi quy ghép cặp)** | `C2` → `C3.1` (`927d572`) | 2.900 → **2.904 (+4)** | 275,51M → **274,29M (−0,442%)** | 9 / 5 / 138 (`p = 0,424`) | 79,86% → **79,95%** (72,4–87,8%) | 152/152 · 0 | 99,4 s / 474 MB |
| **Exp B · `holdout4` (150 ca MỚI CHƯA DÙNG, xác nhận mù 1 lượt)** | **`A0_free` → `HEAD` (`f2c0b93`)** | **2.629 → 2.717 (+88)** | **305,36M → 273,19M (−32,17 m², −10,54%)** | **83 / 0 / 67 (`p = 2,07×10⁻²⁵`)** | **77,38% → 79,76%** (69,6–85,9%) | **150/150 · 0** | **99,5 s / 509 MB** |

*Lưu ý diễn giải trung thực:* `E20` và `E25` là hai lần chạy độc lập của `C2`. Trên tập mới chưa từng dùng **`holdout4`** (`150` ca, `115` cụm thành phần liên thông, cụm lớn nhất `20`), so với **`A0_free`** (xoay tự do `sparrow` trong wrapper tìm kiếm chung, `sep = 1,005 mm`), bản `HEAD` tiết kiệm **`32,17 m²`** vải thừa strict (**95% component-cluster bootstrap CI: `[+22,58, +46,13] m²`**), gồm **`56W/0L/53T` (`+58 bộ, −21,41 m²`)** trên 109 ca `novel` (0 fingerprint trùng 652 tệp cũ) và **`27W/0L/14T` (`+30 bộ, −10,76 m²`)** trên 41 ca `prior_overlap`. Ablation 5 arm trên **`ablation60`** (60 ca mới chưa dùng, 300 lượt @ 100 s): `A0_free` `1.049` → `A1_mrr4` **`1.087` (`+38`, `35W/0L/25T`, `−14,13 m²`)** → `A2_wall_conc` `1.087` (`2W/2L/56T`) → `A3_no_slp` `1.088` (`3W/2L/55T`) → `A4_head` **`1.089` (`+40` vs `A0`, `37W/0L/23T`, `−14,96 m²`)**. Toàn bộ **600/600** tệp output của Trụ cột 4 đã được tái xác minh độc lập cục bộ (`competition_strict`, `0` sai lệch). Bộ **OOD 83 ca (9 họ) @ 30 s** đạt **`83/83` hợp lệ, `0` timeout, `0` dưới ngưỡng** (`geometric_solver` thắng `21/83`). `slp_rescue` cứu nội bộ lũy kế **`+20` ca / `0` thua quan sát** qua **812 lượt chạy Kaggle 100 s** *(không phải 812 ca độc lập vì `E23a–d` lặp 5 nhánh trên cùng 60 ca `dev3`)* (riêng so end-to-end `A4` vs `A3` trên `ablation60` là `+1 bộ, 2W/1L/57T, p = 1,0`, với **`0/5` lượt thử SLP cứu trên `ablation60`** nên `+1` là nhiễu ngẫu nhiên). Mức giảm `WA_strict` phản ánh phần diện tích **vải thừa** trên tấm 6 m cố định, không đồng nhất trực tiếp với phần trăm giảm chi phí mua vải thực tế của nhà máy; `0` lỗi trên `150` ca tương ứng cận trên 95% một phía `≈ 1,98%`.

Quá trình cải tiến ban đầu (báo cáo giai đoạn B0, chưa tái lập riêng từng bước ở môi trường mới):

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
6. Oliveira, J. F., Gomes, A. M., & Ferreira, J. S. (2000). TOPOS: A new constructive algorithm for nesting problems. *OR Spektrum*, 22(2), 263–284.
7. Schrimpf, G., Schneider, J., Stamm-Wilbrandt, H., & Dueck, G. (2000). Record Breaking Optimization Results Using the Ruin and Recreate Principle. *Journal of Computational Physics*, 159(2), 139–171.
8. Umetani, S., & Murakami, S. (2022). Coordinate descent heuristics for the irregular strip packing problem of rasterized shapes. *European Journal of Operational Research*, 303(3), 1009–1026.
9. Gardeyn, J., Vanden Berghe, G., & Wauters, T. (2025). An open-source heuristic to reboot 2D nesting research (`sparrow`, arXiv:2509.13329); và Decoupling Geometry from Optimization in 2D Irregular C&P Problems (`jagua-rs`, arXiv:2508.08341).
10. Gillies, S. và cộng sự. Shapely: manipulation and analysis of geometric objects. https://github.com/shapely/shapely
11. Huangfu, Q., & Hall, J. A. J. (2018). Parallelizing the dual revised simplex method (`HiGHS`). *Mathematical Programming Computation*, 10, 119–142.

> Trước khi nộp, đội nên tự kiểm tra lại thông tin trích dẫn (số trang, năm).

## B5. Kế hoạch và phương pháp

**B5.1 Mục tiêu.** Xây dựng solver trả lời giải hợp lệ 100% trong 2 phút cho mỗi bộ test, tối đa số bộ hoàn chỉnh, kèm công cụ kiểm tra và trực quan hóa phục vụ thực tế sản xuất.

**Nội dung 1: Phân tích dữ liệu và xây dựng checker**
- *Mục tiêu:* có công cụ đánh giá đúng quy tắc chấm.
- *Phương pháp:* thống kê 1000 bộ huấn luyện về số mảnh, số đỉnh và cận trên `⌊L·W / A_bộ⌋`. Checker khớp phép xoay cứng bằng số phức, kiểm tra nằm trong vải và khoảng cách bằng hình học vector (Shapely) với ε = 10⁻⁶.

**Nội dung 2: Thuật toán xếp hai tầng (`C3.1` + dự phòng `C1`) và nén hậu xử lý LP**
- *Mục tiêu:* tối đa số bộ hoàn chỉnh và tỉ lệ sử dụng vải trong giới hạn cứng `≤ 120 s`, luôn giữ lời giải hợp lệ strict.
- *Phương pháp:* (i) Quy đổi knapsack → chuỗi quyết định strip packing có leo thang khung chống overshoot trên lõi `sparrow` (MIT) / `jagua-rs` (MPL-2.0); (ii) thu hồi đệm mép vải `wall_reclaim` (`H_eff = W + 2·sep − 0,004`, kiểm `real_span`, tịnh tiến cứng về gốc) và căn tâm `float64`; (iii) chọn góc `mrr4` + khử đối xứng quay chính xác `Fraction`/KMP $O(k)$ + mở góc tự do cho mảnh chỉ lọt góc chéo; (iv) nén hậu xử lý `Trans-SLP/HiGHS` `float64` cứu đơn điệu các ca sát biên trong cửa sổ dự phòng cuối giờ; (v) đường dự phòng thuần Python `C1` (raster bảo thủ + FFT BLF + nén chính xác + ruin & recreate) tự kích hoạt `< 1 ms` nếu thiếu `spyrrow` hoặc gặp ca biên; toàn bộ vòng đời kiểm soát bằng đồng hồ `monotonic`, IPC không chặn và checkpoint đĩa xác thực `HMAC-SHA256`.

**Nội dung 3: Website trực quan hóa & kiểm định chất lượng (sản phẩm Tấc)**
- *Mục tiêu:* giúp người làm kỹ thuật giác sơ đồ và Ban Giám khảo vận hành hoàn toàn ngoại tuyến với 4 màn hình chức năng thực thụ: **Tối ưu** (theo dõi tiến độ `ProgressEvent` thật + nút Hủy thật Win32 Job Object / POSIX `killpg`), **So sánh A/B** (zoom/pan đồng bộ, bảng đối chiếu KPI strict), **Kiểm định QA trực quan** (tô đỏ cặp mảnh vi phạm, vẽ đoạn chứng nhân `p1–p2` dùng `vector-effect="non-scaling-stroke"`, bấm để zoom tới đúng khe `< 1 mm`) và **Ước tính PPJ** (mô phỏng số tấm nguyên `S = ceil(Q/n_strict)`, chiều dài vải có hao hụt đầu bàn và chênh lệch chi phí, đặt tách biệt khỏi `%ΔWA`).
- *Phương pháp:* server viết hoàn toàn bằng Python stdlib (`web/server.py`, tiến trình con cô lập `web/job_worker.py`) + giao diện HTML/SVG/Canvas (tự chuyển Canvas khi `> 3.000` mảnh hoặc `> 40.000` đỉnh) không có inline JS/CSS (CSP nghiêm ngặt, `0` sink `innerHTML`), tích hợp 3 kịch bản demo tự chứa xác thực SHA-256 (`slp_set_000045` `22→23`, `c1_vs_c31_set_000000` `26→29`, `qa_invalid_set_000000` 4 lỗi), và xuất tách biệt SVG minh họa vs SVG vật lý sạch đơn vị `mm` (9 chữ số thập phân, không chữ/lưới/nền).

**Nội dung 4 (hướng phát triển cho Vòng Chung kết 24+ giờ):**
- Đã chuẩn hóa bộ giao diện mở rộng (`interfaces.py`: `ProblemSpec / SolveConfig / SolveResult / ProgressEvent`) và giữ nguyên vẹn **`138` tệp `finals_reserve`** chưa từng dùng để trong 24+ giờ Vòng Chung kết theo Điều 9 (khởi tạo repository mới sau khi công bố đề) có thể triển khai nhanh các ràng buộc sản xuất thực tế do BTC công bố lúc khai mạc (vd. canh sợi/chiều vải, vùng lỗi vải, đơn hàng phối nhiều cỡ, nhiều tấm vải).
- Khảo sát góc xoay thích nghi theo cạnh tiếp xúc/vùng lõm và tối ưu cục bộ có quay `SE(2)-SLP` cho cụm nghẽn biên.

## B6. Sản phẩm của đề tài

- 01 chương trình giác sơ đồ hai tầng (`C3.1` + `geometric_solver` + dự phòng thuần Python `C1`, kèm kiểm thử `pytest -m "not slow" --ignore=tests/test_pillar3_web.py` trên Linux Kaggle đạt `184 passed, 1 skipped` (`test_legacy_solutions_still_valid` do không đóng gói 20 tệp B0 cũ), `16 slow deselected` + `11/11 passed` `test_pillar3_web.py` cục bộ và `smoke_check.py`), xuất lời giải JSON đúng định dạng BTC trong vòng 2 phút.
- 01 chương trình kiểm định hình học vector độc lập 2 chế độ (`validator.py`: `competition_strict` / `research`), bộ kiểm thử ngoài phân phối 83 ca (`gen_ood_suite.py`) và bộ benchmark ghép cặp (`p4_harness.py`, `analyze_p4.py`).
- 01 website trực quan hóa & kiểm định chất lượng hoàn toàn ngoại tuyến (`Tấc`, 4 màn hình: Tối ưu, So sánh A/B, Kiểm định QA, Ước tính PPJ, kèm 3 kịch bản demo SHA-256).
- 01 bộ hồ sơ kết quả thực nghiệm (`results/p4_summary/`, `docs/05_DECISION_LOG.md`), tài liệu hỏi-đáp BGK (`docs/08_JURY_QA_PREP.md`), kê khai AI minh bạch (`AI_DISCLOSURE.md`) và thông báo giấy phép bên thứ ba (`THIRD_PARTY_NOTICES.md`).
