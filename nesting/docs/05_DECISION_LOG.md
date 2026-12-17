# 05 — Decision log

Không viết lại lịch sử: mục sai thì thêm mục đính chính mới. Mã nguồn tham chiếu bằng git cục bộ trong `repo/` (chưa push).

---

### 2026-12-14 · S0-01 · Nguồn làm việc
- Repo GitHub private không truy cập được bằng tài khoản gh trên máy → dùng ZIP `IT-Hackathon-2026---H-Qu-c-t--main.zip`
  (sha256 `41ee508d…db806`). Tạo git cục bộ, commit/tag `B0` = nguyên trạng; nhánh `dev/p0`. Worktree `wt_b0/` = B0 để benchmark.
- Quyết định: KEEP. Rủi ro: snapshot ZIP có thể cũ hơn nhánh thật trên GitHub → cần đồng đội xác nhận trước khi hợp nhất.

### 2026-12-14 · S0-02 · Recheck 20 lời giải cũ
- Lệnh: validator mới + checker B0 trên `results/solutions/*.json`. Kết quả: 20/20 hợp lệ, tổng n = 337, tổng WA = 53.583.199,58 mm². KEEP số liệu (máy hồ sơ 16 CPU).

### 2026-12-14 · P0-01 · Checker bỏ sót hình tròn → validator độc lập
- Bằng chứng: fixture A (B0 `True/False` theo thứ tự), fixture B (B0 `True/True`). Validator mới: `False/False` cả hai.
- Thay đổi: `validator.py` mới; `checker.check` ủy quyền cho validator; `check_b0` giữ để test.
- Test: `tests/test_validator.py` (89 ca gồm 25 layout ngẫu nhiên so brute force + hoán vị, ngưỡng ±ε, schema). KEEP.

### 2026-12-14 · P0-02 · Raster tròn thiếu phủ
- Bằng chứng: thiếu ô bắt buộc tới 0,19 mm (`Orientation`, r ≥ 200 ở res 3) và 0,96 mm (`Layout.raster`, r = 200). Polygon đạt.
- Thay đổi: mặt nạ tròn chính xác; `safe_quad_segs` (q = 8 ở res 2–4 → polygon không đổi). Test `tests/test_raster_safety.py`: B0 fail 9/27, bản sửa pass 27/27. KEEP.

### 2026-12-14 · P0-03 · Deadline cứng, incumbent, dump đã kiểm
- Thay đổi: `Packer.run` anytime (trả bộ đã đủ khi hết giờ) + sinh mục lười; bỏ `deadline + 15`; `Process + Queue` với checkpoint;
  coordinator dừng cứng tại `T_ENTRY + T − 2 s`; `select_valid`; `dump` ghi tạm → đọc lại → kiểm → `os.replace`; CLI đo từ `T_ENTRY`.
- Test: `tests/test_solver_p0.py` — kết quả ở mục E00 bên dưới.

### 2026-12-14 · E00a · Tái lập B0 trên laptop (legacy20, --time 60, 4 worker)
- Run: `results/runs/E00_B0_t60_w4/` (solver = worktree `wt_b0`, tag B0). Laptop i5-1135G7 4C/8T, 7,7 GB.
- Kết quả: 20/20 hợp lệ (strict), **tổng n = 339** (CSV cũ trên máy 16 CPU: 337; +1 ở 000400 và 000600, còn lại trùng),
  tổng WA_strict = 53.096.818,92 mm²; wall mean 56,6 s, **max 76,8 s (set_000250) dù `--time 60`** → xác nhận thực tế lỗi thiếu
  cận thời gian cứng (`deadline + 15` ở lượt đầu + `pool.map` chờ mọi worker). RSS đỉnh 957 MB (set_000750).
- Nhận xét: B0 dừng theo đồng hồ nên n dao động ±1 giữa máy/lần chạy; hiệu ứng nhỏ cần ≥ 2–3 lần chạy mới kết luận.

| test | n CSV cũ (16 CPU) | n laptop | U | wall (s) | RSS (MB) |
|---|---|---|---|---|---|
| 000000 | 26 | 26 | 35 | 55.5 | 475 |
| 000050 | 16 | 16 | 23 | 49.3 | 646 |
| 000100 | 15 | 15 | 21 | 62.2 | 614 |
| 000150 | 7 | 7 | 10 | 52.9 | 792 |
| 000200 | 18 | 18 | 24 | 61.5 | 566 |
| 000250 | 31 | 31 | 42 | **76.8** | 730 |
| 000300 | 16 | 16 | 21 | 61.5 | 756 |
| 000350 | 8 | 8 | 12 | 58.9 | 742 |
| 000400 | 27 | 28 | 36 | 61.9 | 513 |
| 000450 | 24 | 24 | 36 | 62.7 | 530 |
| 000500 | 9 | 9 | 12 | 52.1 | 821 |
| 000550 | 9 | 9 | 12 | 46.3 | 703 |
| 000600 | 27 | 28 | 37 | 61.7 | 537 |
| 000650 | 14 | 14 | 18 | 61.7 | 766 |
| 000700 | 24 | 24 | 34 | 46.6 | 531 |
| 000750 | 7 | 7 | 11 | 40.6 | 957 |
| 000800 | 12 | 12 | 17 | 46.8 | 794 |
| 000850 | 12 | 12 | 16 | 54.8 | 844 |
| 000900 | 15 | 15 | 20 | 61.6 | 903 |
| 000950 | 20 | 20 | 28 | 56.8 | 693 |

### 2026-12-14 · E00b · Input tổng hợp có hình tròn / mảnh tí hon (B0 vs B0-fixed, --time 30, 4 worker, 1 lần chạy)
Input ở `runs_tmp/synth/` (ngoài repo): `mixed` (2 chữ nhật, chữ L, tròn r=120, 2 tròn r=15), `bigc` (tròn r=200 + 3 tròn r=40),
`tiny` (40 tròn r=1/bộ, U = 71.619).

| input | B0 n / wall / RSS | B0-fixed n / wall / RSS | hợp lệ |
|---|---|---|---|
| mixed | 38 / 20,2 s / 348 MB | 38 / 16,9 s / 408 MB | cả hai |
| bigc | 52 / 17,7 s / 346 MB | 52 / 14,8 s / 349 MB | cả hai |
| tiny | **0 / 46,5 s (vượt 16,5 s) / 1.468 MB** | 93 / 27,6 s / 295 MB | cả hai |

- Chưa tái hiện được lời giải B0 sai do raster tròn (bố cục thực tế không chạm vùng thiếu phủ) → giữ là **giả thuyết**; bản sửa vẫn
  cần vì chứng minh an toàn đã hỏng và validator cuối là lưới an toàn.
- `tiny`: 93 bộ vẫn rất xa cận trên → cần fast path lưới đều cho mảnh nhỏ (P2), chưa làm.
- Test subprocess (`pytest -m slow`): 5/5 pass — worker crash giữ kết quả worker khác, worker treo bị dừng cứng và checkpoint được dùng,
  wall < T + 2 s ở mọi ca.

### 2026-12-14 · E00c · B0-fixed trên legacy20 (--time 60 end-to-end, 4 worker, commit 26e6f93)
- Run: `results/runs/E00_B0fixed_t60_w4/`. So với E00a (cùng máy, cùng worker, cùng `--time`, 1 lần chạy mỗi bên):

| | B0 (E00a) | B0-fixed (E00c) |
|---|---|---|
| hợp lệ strict / timeout | 20/20 / 0 | 20/20 / 0 |
| tổng n | 339 | **341** (thắng 2: 000250 31→32, 000450 24→25; hòa 18; thua 0) |
| tổng WA_strict (mm²) | 53.096.818,92 | **52.635.085,01** (−461.733,91) |
| wall mean / max (s) | 56,6 / **76,8** | 46,0 / **57,5** |
| RSS đỉnh mean / max (MB) | 696 / 957 | 829 / 1.344 |

- Diễn giải: P0 không đổi thuật toán tìm kiếm; +2 bộ **không được tính là cải tiến thuật toán** (1 lần chạy, B0 dao động ±1).
  Điều chắc chắn: thời gian nay nằm dưới ngân sách ở mọi ca (B0 vượt 16,8 s), và không hồi quy n trên ca nào.
- RSS tăng ~19% trung bình: chưa rõ nguyên nhân; máy đo chỉ còn ~1 GB RAM trống nên RSS nhiễu (Windows cắt working set). Mở việc profile RSS từng tiến trình ở E01.
- Thời gian ngắn hơn ở nhiều ca vì `--time` nay tính end-to-end và trừ 2 s dự phòng; worker kết thúc sớm khi improve không thêm được bộ (như B0).

### 2026-12-14 · GATE P0 — ĐẠT (có điều kiện)
- [x] Test hồi quy + vi sai: `python -m pytest` 126/126 pass (121 nhanh + 5 subprocess).
- [x] 20 lời giải cũ vẫn hợp lệ; fixture sai đều fail, không phụ thuộc thứ tự.
- [x] File đầu ra được đọc lại và kiểm trước khi `os.replace`; crash/treo/mảnh tí hon fallback đúng, wall < T + 2 s.
- [x] Benchmark strict có artifact (E00a, E00c).
- Điều kiện còn mở: (1) đo overhead/RSS trên máy gần máy chấm; (2) RSS tăng chưa giải thích; (3) chưa tái hiện lời giải B0 sai do raster tròn.
- Quyết định: **KEEP B0-fixed** làm bản hợp lệ hiện hành (nhánh `dev/p0`), B0 giữ ở tag để rollback. Được phép sang Stage 2 (E01–E03).

### 2026-12-14 · E00d · Mốc dev60 cho B0-fixed (--time 60, 4 worker, commit 874385a; user đồng ý chạy)
- Run: `results/runs/E00d_B0fixed_dev60_t60_w4/`. 60/60 hợp lệ strict, 0 timeout (harness 120 s).
  **Tổng n = 940, tổng WA_strict = 160.107.174,9955 mm²** — đây là mốc so sánh cho E01–E03 trên dev60.
- Thời gian: mean 52,6 s, p95 60,4 s, **max 65,7 s (set_000252) > `--time 60`**; RSS đỉnh max 1.604 MB.
- Điều tra set_000252: log run ghi `solve` xong ở 61,1 s (mốc dừng cứng 58 s), wall nội bộ 64,3 s. Chạy lại cùng lệnh: 54,4 s
  (`loop_end 54,20 / join_end 54,21 / select_end 54,28`) → **không tái hiện**. Lúc đo máy chỉ còn ~970 MB RAM trống, Windows
  "Memory Compression" 828 MB (Chrome chiếm nhiều) → giả thuyết: tiến trình điều phối bị đói CPU/RAM. Chưa chứng minh.
- Thay đổi nhỏ (không đổi thuật toán): `join` tổng bị chặn bởi `hard + 0,5 s` (trước là 2 s mỗi worker, tối đa 8 s);
  log `-v` thêm mốc `loop_end/join_end/select_end` để lần sau quy được nguyên nhân. Test 126/126 pass.
- Hệ quả: với `--time 100` mặc định còn 20 s dự phòng tới 120 s; vượt 5,7 s như trên vẫn an toàn. **Không nâng mặc định lên 110**
  cho tới khi đo trên máy không bị áp lực RAM. Khi benchmark: đóng Chrome để giảm nhiễu.

### 2026-12-14 · S0-03 · Repo GitHub đã public
- Clone `kaitokid9569/IT-Hackathon-2026---H-Qu-c-t-` (1 commit `3d9b920`): **trùng khớp B0 từ ZIP** (`diff -r --strip-trailing-cr` rỗng).
  Git cục bộ vẫn giữ lịch sử P0; chưa push gì lên GitHub.

### 2026-12-14 · E01-profile · cProfile 1 worker, --time 60 (000150, 000250, 000750)
- Artifact: `results/profile/E01p_*.prof`. Tỉ lệ thời gian cộng dồn:

| | 000150 | 000250 | 000750 |
|---|---|---|---|
| `Packer._eval_window` (FFT tìm vị trí) | 39,5 / 48,4 s (82%) | 24,4 / 55,9 s (44%) | 23,4 / 33,1 s (71%) |
| ↳ `irfft2` | 19,4 s | 12,1 s | 12,3 s |
| ↳ xử lý mảng tự thân (`ok`, score, argmin) | 15,0 s | 9,1 s | 8,1 s |
| `compact._slide` (shapely distance) | 4,8 s | **26,6 s** | 4,7 s |
| số lượt greedy `run` | 6 | 4 | 6 |

- Kết luận: (1) mỗi lượt greedy 4–7 s ⇒ đa khởi tạo chỉ ~4–6 cấu hình/worker; (2) gần nửa chi phí FFT là xử lý mảng sau FFT
  (có thể cắt vùng hợp lệ trước khi tính) — hướng tăng tốc không đổi kết quả; (3) compaction có ca chiếm một nửa thời gian.

### 2026-12-14 · E01a · Ép res = 3 mọi lượt (legacy20, 60 s, 4 worker) — **REJECT**
- Run `E01a_res3_legacy20_t60_w4`: 20/20 hợp lệ; tổng n 323 (E00c: 341), ΔWA_strict +4.033.776,52; thắng/hòa/thua 0/16/4
  (000250 −12, 000600 −3, 000400 −2, 000450 −1). Lưới mịn làm mỗi lượt chậm hơn ⇒ ít lượt/ít thời gian compaction trong 60 s.
- Ghi chú: res 3 vẫn còn trong hỗn hợp ngẫu nhiên của B0 (1/3 số lượt). Không ép.

### 2026-12-14 · E02a · Thêm 4 góc đều (extra = 4) — **REJECT**, làm lộ lỗi P0-04
- Run `E02a_extra4_legacy20_t60_w4`: tổng n 308; ΔWA_strict +9.797.774,27; 0/13/7 (000950 **−20 → n = 0**, 000600 −7, 000450 −2, …).
- 000950: log "4 worker không kịp kết thúc" — không worker nào gửi checkpoint trước mốc dừng cứng ⇒ lời giải rỗng (vẫn hợp lệ).
- Kết luận: thêm góc đều đặn tăng chi phí tuyến tính mà không bù được ở 60 s. Nếu thử góc lại thì phải là góc có chọn lọc + coarse-to-fine.

### 2026-12-14 · P0-04 · Deadline trong vòng quét + checkpoint mỗi lượt greedy
- Nguyên nhân E02a/000950: `Packer.run` chỉ kiểm giờ giữa các mảnh; một `find(full=True)` × nhiều góc dài vài giây; checkpoint chỉ gửi
  sau khi kết thúc cả pha greedy.
- Sửa: `_eval_window` kiểm deadline trước mỗi góc; `run` dừng ngay khi quét dở (không đặt, không gỡ bộ do quét dở); worker gửi
  `ckpt` mỗi khi greedy có lời giải tốt hơn. Test mới `test_cli_slow_config_still_returns_sets` (extra = 12, 20 s).
- Test CLI nâng ngân sách 12/15 s → 20 s: trên laptop đang thiếu RAM, spawn + import có thể ăn 5–8 s nên 12 s làm test chập chờn
  (chạy tay vẫn n = 38 / 10 s). Giới hạn đã biết: ngân sách < ~15 s trên máy tải nặng có thể ra n nhỏ.
- 127/127 test pass. Hồi quy legacy20: xem E00e.

### 2026-12-14 · E00e/E00f · Hồi quy sau P0-04 — **KEEP (an toàn), hiệu ứng lên n: NEED MORE EVIDENCE**
- E00e legacy20 (142db55): 20/20 hợp lệ, tổng n **338** (E00c 341, B0 339), WA_strict 53.456.847,86; wall mean 55,3 / max 58,5 s; RSS max 1.112 MB.
  Khác E00c: 000200 −1, 000250 −1, 000450 −1.
- E00f: lặp 3 ca đó, 2 lần mỗi bản (bản trước `52ec22f` vs bản sau `142db55`):

| ca | trước r1 | sau r1 | trước r2 | sau r2 | E00c (trước) |
|---|---|---|---|---|---|
| 000200 | 17 | 17 | 17 | 18 | 18 |
| 000250 | 31 | 31 | 31 | 28 | 32 |
| 000450 | 24 | 24 | 23 | 23 (wall **62,1 s**) | 25 |

- Đọc kết quả: chính bản trước cũng tụt 1 bộ so với E00c trên cả 3 ca và chạy sát mốc 58 s ở mọi ca (E00c: 41–57 s) ⇒ **máy đang
  chậm hơn lúc đo E00c**. Ngay sau khi chạy: CPU tổng 53% khi solver không chạy, Chrome ~1,5 GB, RAM trống 1,6 GB. Nhiễu môi trường
  (±1…4 bộ, 000250 dao động 28–32) lớn hơn hiệu ứng cần đo ⇒ không kết luận P0-04 làm giảm n.
- Giữ P0-04 vì nó sửa một lỗi an toàn đã tái hiện (n = 0 ở E02a). Lần vượt 62,1 s nằm trong dự phòng của `--time 100` mặc định.
- **Bài học quy trình:** trên laptop này, so sánh ±1 bộ bằng 1 lần chạy là vô nghĩa. Từ giờ: (a) chạy benchmark khi đã đóng
  Chrome/ứng dụng nặng; (b) ≥ 3 lần lặp cho các ca có chênh lệch; (c) ưu tiên thay đổi **bảo toàn kết quả** (tăng tốc cho ra đúng
  cùng bố cục khi chạy tất định `exp.py`) vì đo được mà không cần thống kê.

### 2026-12-14 · E01b · Cắt vùng chỉ số hợp lệ trong `_eval_window` — **KEEP**
- Parity tất định (`benchmarks/parity.py`, deadline None, seed 7, 5 file × 3 cấu hình): chữ ký bố cục **trùng 15/15**;
  tổng thời gian 199,5 s → 186,3 s (~7%). Thêm: bỏ hẳn `irfft` khi vùng hợp lệ rỗng.
- E01c (cận dưới điểm để bỏ `irfft` tiếp xúc): parity trùng nhưng 191,9 s — không lợi (cắt tỉa hiếm khi kích hoạt) ⇒ **REJECT**, đã gỡ.
- Microbenchmark một cửa sổ (F = 400×360): `irfft2` 1,25 ms, `rfft2` 1,9 ms, nhân phổ 0,08 ms, xử lý điểm 0,24 ms ⇒ nút thắt là
  số lần gọi FFT (2 × số góc × số lần đặt). Tăng tốc lớn hơn cần giảm số lần FFT (vd. ít góc hơn ở lượt đầu, cửa sổ hẹp) — sẽ đổi kết quả,
  phải đo thống kê.

### 2026-12-14 · E03a · Đóng góp của `improve` (nén vector + nhồi bộ), legacy20, 60 s, 4 worker — số liệu
- Run `E03a_improve_gain_legacy20_t60_w4`: 20/20 hợp lệ, tổng n 338 (giống hệt E00e), wall max 58,2 s.
- Log mỗi worker `(n sau greedy, n cuối, giây kết thúc greedy)`:
  - Pha greedy kết thúc ở **21–49 s** (danh nghĩa 40% ≈ 23 s): lượt greedy bắt đầu trước mốc vẫn chạy tiếp tới khi xong ⇒ `improve`
    chỉ còn ~10–35 s.
  - `improve` nâng **n tốt nhất của ca** thêm +1 ở 3/20 ca (000000 25→26, 000550 8→9, 000600 27→28); nâng worker yếu lên bằng
    worker mạnh ở nhiều ca khác (000100, 000300, 000450, 000650); 0 ở 11 ca.
  - 000250: 2 worker chỉ có checkpoint (một worker kẹt ở lượt greedy chậm, chỉ 19 bộ) — đúng cơ chế P0-04, không mất lời giải.
- Kết luận: `improve` có ích (+1 ở 15% ca) nhưng thời gian dành cho nó bị greedy lấn. Giả thuyết E03b: chặn lượt greedy mới khi
  thời gian còn lại < thời gian ước của một lượt (dựa trên lượt trước) để `improve` có đủ ~45% ngân sách. Cần ≥ 3 lần lặp để đánh giá.

### 2026-12-14 · A04 · Diện tích hao nằm ở đâu? (phân tích output E00e, không chạy solver) — **đổi hướng lộ trình**
- Câu hỏi phản biện: n chỉ đạt 73% cận trên U (338/465), độ phủ trung bình 0,70. Phần hao do raster bảo thủ (đệm
  g/2 + 0,02 + h√2/2 ≈ 3,35 mm mỗi phía ở res 4) hay do chất lượng sắp xếp?
- Đo (`experiments/gap_stats.py`): khoảng cách tới mảnh gần nhất có **trung vị 1,02 mm** ở 19/20 ca (p10–p90 1,02–1,03) — bước nén
  vector đã kéo mảnh sát nhau ⇒ **giả thuyết "đệm raster gây hao" bị bác bỏ**. Ngoại lệ 000900: trung vị 4,35 mm (nén không
  kịp chạy?) — theo dõi riêng.
- Đo (`experiments/waste_stats.py`): mật độ trong phần chiều dài đã dùng chỉ **0,67–0,77**; mảnh khá lồi (diện tích/bao lồi
  0,76–0,92); dải thừa cuối tấm 11–638 mm. ⇒ Hao chủ yếu ở **chất lượng tìm kiếm bố cục** (BLF tham lam 4–8 góc, không tìm kiếm
  cục bộ toàn cục), không ở hình học kiểm va chạm.
- Hệ quả lộ trình: ưu tiên kỹ thuật tìm kiếm có bằng chứng cho mật độ cao — họ overlap minimization + GLS (R3 đã đọc toàn văn,
  mức F). E04 = chèn bộ n+1 cho phép chồng lấn rồi khử chồng lấn bằng GLS trên đúng raster bảo thủ (chồng lấn 0 ⇒ hợp lệ theo
  cùng lập luận P0). R6 (Egeblad 2007) không lấy được toàn văn/abstract (nhà xuất bản chặn, không bản mở) ⇒ không dùng làm căn cứ chi tiết.
- Hạ tầng: benchmark chuyển sang notebook Kaggle CPU private (`benchmarks/kaggle/build_kernel.py`, dataset private
  `nest-train-data`) để giảm nhiễu máy và chạy song song; laptop chỉ smoke test.

### 2026-12-14 · E04-proto · Prototype OMP+GLS trên raster (`experiments/omp_proto.py`) — đang đo
- Kế thừa R3: hàm phạt chồng lấn có trọng số theo cặp α_ij (khởi 1), cập nhật (14) α_ij += f_ij / max f khi kẹt; fast local
  search (chỉ xét mảnh đang chồng lấn, kích hoạt hàng xóm trước/sau khi di chuyển); Alg.2 line search ngang/dọc luân phiên,
  có vị trí không chồng thì lấy trái/thấp nhất; Alg.3 thử mọi góc theo thứ tự ngẫu nhiên.
- Lệch có chủ đích: f_ij = số ô raster chồng lấn (R3 dùng độ xuyên ngang/dọc); line search tính bằng FFT 1D theo trục dài trên dải
  chứa mảnh (R3 dùng double scanline + corner detection); chèn mảnh mới vào vị trí ít chồng lấn nhất trên cả tấm.
- Smoke 000150 (laptop, 30 s, 1 tiến trình): bản cửa sổ 2D bán kính 160 mm kẹt (1532 → 124 ô sau 1.367 bước) vì không đưa mảnh đi
  xa được ⇒ đổi sang line search toàn chiều như R3 (`omp1d`); thêm biến thể chèn từng mảnh + GLS ngay (`omp1dp`).
- Đo trên Kaggle (CPU 4 nhân, 4 ca song song, mỗi ca 1 tiến trình, 60 s, cùng greedy cấu hình 0 ⇒ n_greedy giống nhau):

| mode | tổng n legacy20 | số ca thêm được bộ |
|---|---|---|
| `improve` (hiện hành: nén vector + nhồi) | **335** | 4 (000000, 000450, 000600, 000650) |
| `omp` (cửa sổ 2D) | 331 | 0 |
| `omp1d` (line search toàn chiều, R3 Alg.2) | 331 | 0 |
| `omp1dp` (chèn từng mảnh + GLS) | 331 | 0 (thường kẹt ở 1–8 ô chồng lấn cuối) |

- **REJECT** họ OMP-trên-raster-res-4. Phản biện nguyên nhân (có số đo):
  1. Raster bảo thủ làm phình diện tích mảnh: đệm 3,35 mm/phía ở res 4 ⇒ +9–14% diện tích (đo bằng buffer shapely trên 10 file;
     mức cần thiết cho khe 1 mm chỉ +1,3–2,1%; res 2 ⇒ +5–8%). `improve` làm việc trên hình chính xác nên thắng dù thuật toán đơn giản.
     Kết luận A04 "đệm không gây hao" chỉ đúng cho **lời giải cuối** (đã nén vector), sai cho **pha tìm kiếm** — sửa lại ở đây.
  2. Python quá chậm cho GLS: 4–7 ms/bước, ~5.000 bước/45 s, vòng CDH thứ 2 chưa hội tụ; R3 chạy C với k_max = 200 vòng CDH.
- Bài học: trước khi cài thuật toán tìm kiếm mạnh, phải kiểm **biểu diễn hình học** mà nó chạy trên có để lại đủ dư địa không
  (ở đây 9–14% diện tích bị khóa bởi phần đệm raster ≈ cỡ 1 bộ cần thêm). Câu hỏi kế: độ phân giải có phải nút thắt thật? ⇒ E05.

### 2026-12-14 · E05 · Chẩn đoán trần độ phân giải (Kaggle CPU, legacy20, 240 s, 4 worker) — **không đầu tư res 2**
- E05a mặc định (res 4/3) vs E05b `--override '{"res": 2.0}'`, cùng ngân sách dài 240 s (`run_bench --hard-timeout 300`, chỉ chẩn
  đoán; không phải cấu hình nộp). Nếu res 2 thắng rõ ở ngân sách dài ⇒ đáng đầu tư tăng tốc để res mịn chạy kịp 100 s; nếu không ⇒ bỏ.
- Kết quả (Xeon 2,2 GHz 4 vCPU): E05a n **343**, E05b res 2 n **346** (+3; thắng 4 / thua 1; sign test p = 0,375), 20/20 hợp lệ cả hai;
  E05b wall max 201 s, RSS đỉnh 2,7 GB.
- Đọc: trần lợi ích của raster mịn **nhỏ** (+0,9%) dù cho gấp 2,4 lần thời gian ⇒ khi đã có nén chính xác, độ phân giải không phải
  nút thắt chính; E07 (`inc`) đạt +4 ở 60 s/1 tiến trình với chi phí thấp hơn nhiều. Không làm tăng tốc res 2.
- Phát hiện phụ: ở 240 s solver **tự dừng sớm** (wall 110–145 s) vì `improve` thoát khi không nhồi thêm được bộ ⇒ thời gian thừa bị
  bỏ phí; ủng hộ E09 (dồn thời gian cho multi-start).

### 2026-12-14 · E03b · `greedy_guard` (chặn lượt greedy mới khi dự đoán vượt mốc 40%) — **REJECT (giữ cờ, mặc định tắt)**
- Laptop rảnh (không Chrome), legacy20, 60 s, 4 worker, xen kẽ guard r1 → mốc r3 → guard r2:

| run | tổng n | khác mốc |
|---|---|---|
| E00e / E03a / E03b_base_r3 (mốc, 3 lần) | 338 / 338 / 338 | — (3 lần **trùng từng ca**) |
| E03b_guard_r1 | 338 | 000200 +1, 000400 −1 |
| E03b_guard_r2 | 338 | 000200 +1, 000600 −1 |

- Hiệu ứng ròng 0; +1 ở 000200 lặp lại nhưng bị trả bằng −1 ở ca khác ⇒ không đủ bằng chứng để đổi mặc định.
- Bài học đo đạc: khi máy rảnh, mốc **tất định trên thực tế** (3 lần trùng hệt) ⇒ nhiễu ±1–4 ở E00f là do tải máy, không do solver.
  Vẫn đo quyết định chính trên Kaggle (máy đồng nhất, chạy song song).

### 2026-12-14 · E06 · Greedy BL trên NFP chính xác (pyclipper Minkowski) — **REJECT (quá chậm trong Python)**
- `experiments/nfp_blf.py`: NFP = (A ⊕ đĩa g+SAFETY) ⊕ (−B) bằng `pyclipper.MinkowskiSum` + lấp lõi; vị trí = IFP − ∪NFP (Clipper).
- 000150: **0,45 s/NFP** (A phình có nhiều đỉnh cung × B tới 96 đỉnh ⇒ hàng nghìn tứ giác cần hợp); 90 s chưa xếp xong bộ đầu.
  Số cặp (loại × góc)² ≈ 10⁴ ⇒ không thể trong 100 s. Muốn theo hướng này cần phân rã lồi + cache theo cặp — để sau, chi phí cao.

### 2026-12-14 · E07 · Nén chính xác từng mảnh ngay khi đặt (`Packer.run_inc`) — **ứng viên mạnh, đang xác nhận (E08)**
- Căn cứ: R3 Alg.5 (Construct = đặt rồi Compact trượt trái/xuống luân phiên); nguyên nhân gốc đo ở E04 (raster res 4 làm mảnh
  phình 9–14% trong pha tìm kiếm). Cách làm: raster chọn chỗ như cũ ⇒ trượt chính xác trái→xuống→trái (khoảng cách thật ≥ g+SAFETY)
  ⇒ đóng dấu lại lưới bằng **hình thật đã trượt** (mặt nạ như `Layout.raster`, cùng lập luận an toàn P0) ⇒ mảnh sau thấy chỗ trống thật.
- Prototype (`experiments/inc_compact.py`, Kaggle, legacy20, 60 s, 1 tiến trình, cấu hình 0):

| mode | n greedy | n cuối |
|---|---|---|
| greedy + `improve` (hiện hành) | 331 | 335 |
| `inc` (không improve) | **339** | **339** |
| `inc` + improve | 339 | 339 |

  Thắng 5 ca (000100 +1, 000400 +2, 000450 +1, 000700 +1, 000000/000600/000650 bằng improve), thua 000250 −1 (837 mảnh, `inc`
  chạm hạn 60 s). 20/20 hợp lệ. `inc` thường xong ở 14–41 s ⇒ còn thời gian cho multi-start.
- Tích hợp (cờ, mặc định tắt): `Packer.run_inc` + `to_output_mm`, `compact.improve_layout` (+ `Layout.from_mm`), worker đọc
  `cfg["inc"]` (`--override '{"inc": true}'`). Input có hình tròn ⇒ `run_inc` quay về `run()` (chưa hỗ trợ trượt tròn).
  121 test nhanh pass. Smoke laptop 000400: `--time 40` chỉ n = 16 (4 worker song song chưa xong lượt nào) nhưng `--time 100` n = 29
  (mốc 60 s: 28) ⇒ **nhạy với ngân sách**; phải đo ở đúng ngân sách triển khai.
- E08 (đang chạy, Kaggle): dev60 (chưa dùng khi phát triển E07 ⇒ kiểm tổng quát hóa), `--time 100`, A mặc định vs B `inc`,
  ghép cặp cùng máy theo từng ca, đảo thứ tự AB/BA (`benchmarks/ab_interleave.py`), 2 kernel × 30 ca.

### 2026-12-14 · E07b · Trượt bằng conservative advancement (dời đúng khoảng cách Euclid − (g+SAFETY)) — **REJECT**
- Ý tưởng chuẩn trong phát hiện va chạm (bước an toàn theo bất đẳng thức tam giác) để bớt số lần gọi `shapely.distance` trong
  `_slide_exact` (~28% thời gian `run_inc`, profile 000250: 2.598 lần trượt × ~3,8 ms).
- Đo (laptop rảnh, 1 tiến trình, run_inc cấu hình 0): 000250 35,0 s → **60,2 s** (n 32 = 32); 000400 39,9 → 40,8 s, n 29 → **28**.
- Phản biện: mảnh do raster đặt thường tiếp xúc **chéo/song song** với vật cản ⇒ khoảng cách Euclid giảm rất chậm theo hướng trượt,
  CA tiến từng bước nhỏ rồi vẫn phải chia đôi ⇒ tốn hơn. Đã hoàn nguyên code.
- Ghi chú phụ: `run_inc` 1 tiến trình trên 000250 đạt n = 32 trong 35 s (mốc đa worker 60 s: 31).

### 2026-12-14 · E10 · Raster SÁT (đệm g/2+SAFETY, bỏ h√2/2) để tìm ứng viên + kiểm chính xác, lỗi thì quay về lưới bảo thủ — **REJECT**
- Ý: bớt phần lỗ hẹp bị raster bảo thủ chặn (đề cũng khuyên "kiểm tra lại bằng hình học vector"). Code thí nghiệm ở commit này
  (`Packer(tight=True)`, `experiments/inc_compact.py` mode `inctight`), sau đó gỡ khỏi solver.
- 000400, 1 tiến trình: `inc` n 29 / 28,8 s; `inctight` n **28** / 41,4 s; ứng viên sát hợp lệ chính xác chỉ **36/506** (470 vi phạm).
- Phản biện: vị trí tốt nhất trên lưới sát chính là chỗ "chạm" theo raster ⇒ sai số < 1 ô gần như luôn làm vi phạm khe; tốn gấp đôi
  FFT mà không thu được lỗ hẹp. Hướng lấy lại lỗ hẹp phải là hình học chính xác (NFP) chứ không phải raster lỏng hơn.

### 2026-12-14 · E08 · `inc` trong solver đầy đủ, dev60 @100 s, Kaggle, ghép cặp cùng máy — **KEEP (bật mặc định sau holdout)**
- A mặc định vs B `{"inc": true}`: n **947 → 969 (+22)**; thắng 22 / thua **0** / hòa 38; sign test p < 0,0001; WA_strict
  157.822.004,19 → 149.012.204,39; 60/60 hợp lệ cả hai; wall max 98,1 / 98,0 s; không timeout.
- dev60 chưa dùng khi phát triển E07 (E07 đo trên legacy20) ⇒ bằng chứng tổng quát hóa; xác nhận lần cuối trên holdout150.

### 2026-12-14 · E09 · `inc` + `greedy_frac` 1.0 (bỏ improve, dồn thời gian multi-start), dev60 @100 s — **REJECT**
- n 969 → 970 (+1), thắng 2 / thua 1, p = 1,0. Không đủ bằng chứng.
- Kiểm tái lập: nhánh A của E09 (`inc`, máy Kaggle khác) **trùng hệt** nhánh B của E08 (969; WA 149.012.204,39) ⇒ solver tất định
  giữa các máy cùng loại ở ngân sách này.

### 2026-12-14 · E11 · Ruin & recreate đuôi (R9) sau greedy `inc` (prototype 1 tiến trình, legacy20 @100 s) — **dương, tích hợp E12**
- `inc` 341 → `inc + R&R` **344** (+3: 000200, 000850, 000950; 0 thua; 20/20 hợp lệ); 25–103 lượt thử/ca.
- Một tiến trình `inc`+R&R 100 s (344) vượt mặc định 4 worker 240 s (E05a 343).

### 2026-12-14 · E12-fix · `run_inc` O(n²) khi rất nhiều mảnh — **sửa (bảo toàn kết quả)**
- Kiểm độ bền trên input tổng hợp (`runs_tmp/synth`): bigc n 51, mixed (tròn ⇒ quay về `run()`) n 38 hợp lệ; **tiny** (mảnh rất
  nhỏ, cận trên hàng chục nghìn bộ) @100 s: mặc định n 193 / wall ngoài 99 s, nhưng `inc+rr` **n = 0, wall ngoài 113 s** (sát 120 s).
- Nguyên nhân: `_slide_exact` dựng lại `np.asarray(boxes)`/`np.asarray(geoms)` từ list mỗi lần trượt ⇒ O(n²) theo số mảnh; worker
  không kịp trả trước hạn cứng, checkpoint không kịp gửi.
- Sửa: mảng `G` (object) / `B` (n×4) giữ sẵn, nới đôi dung lượng; gỡ bộ bằng mặt nạ. Parity tất định (`run_inc`, không deadline)
  với bản trước: chữ ký bố cục **trùng** ở 000150, 000500. Sau sửa: tiny `inc+rr` @100 s **n = 280** (mặc định 193), wall ngoài 99,2 s.
- Test thêm `test_cli_inc_rr_many_small_pieces_bounded` (hợp lệ + đúng giờ; không tái hiện được lỗi O(n²) trong 20 s — đã ghi rõ).
- E12 trên Kaggle đang chạy bằng bản trước sửa (cả hai nhánh cùng bản; bố cục giống hệt, chỉ khác tốc độ ở ca rất nhiều mảnh) ⇒ so
  sánh vẫn hợp lệ; holdout sẽ dùng bản đã sửa.

### 2026-12-14 · A05 · res 3 dưới `inc` (đo sơ bộ, laptop, `run_inc` tất định 1 tiến trình) — ứng viên vòng 2
- 000100: res 4 n 15 / 17,0 s; res 3 n 15 / 25,5 s. 000400: 29 / 19,9 s vs **28** / 32,8 s. 000700: 25 / 11,2 s vs **24** / 16,9 s.
- Đọc: dưới `inc`, raster mịn hơn không còn lợi (nén chính xác đã lấy lại phần đệm) mà chậm ~1,5×. `_rand_cfg` vẫn rút res 3 với
  xác suất 1/3 ⇒ ứng viên vòng 2: khi `inc` chỉ dùng res 4. Chỉ 3 ca ⇒ phải A/B trên `dev2` trước khi đổi.
- Split vòng 2: `dev2` (60) và `holdout2` (152) từ 770 file chưa dùng (`benchmarks/make_splits2.py`), vì holdout150 dùng ở E13.

### 2026-12-14 · E12 · `inc` vs `inc + rr` (ruin & recreate đuôi trong worker), dev60 @100 s — **trung tính–dương, chưa đủ chứng cứ**
- n 969 → 971 (+2), thắng 3 / thua 1, p = 0,625; WA_strict 149.012.204,39 → 148.062.080,59; 60/60 hợp lệ; wall max 94,1 / 97,8 s.
- Phản biện: prototype 1 tiến trình (E11) +3/0 nhưng trong solver 4 worker, các worker thường đã hội tụ cùng n sau greedy ⇒ R&R ít
  dư địa. Gộp E11 + E12: 6 thắng / 1 thua (p ≈ 0,125) — hướng dương nhất quán, chưa có ý nghĩa.
- Bước kế: E14 trên `dev2` (tập mới) `inc` vs `inc+rr` để có thêm 60 ca; holdout E13 (mặc định vs `inc+rr`) đang chạy.

### 2026-12-14 · E13 · HOLDOUT150 (dùng một lần): mặc định cũ vs `inc + rr`, Kaggle CPU @100 s, ghép cặp AB/BA — **KEEP ⇒ đổi mặc định**
- n **2.511 → 2.585 (+74, +2,9%)**; thắng **70** / thua **0** / hòa 80; sign test p < 0,0001; WA_strict 387.795.430,14 →
  359.333.241,55; 150/150 hợp lệ cả hai; wall max 98,0 / 98,0 s; RSS đỉnh 1.986 / 1.889 MB; không timeout.
- Quyết định: `DEFAULT_CFG = {"inc": True, "rr": True}` trong `solver.py` (tái lập bản cũ: `--override '{"inc": false, "rr": false}'`).
  128/128 test pass sau đổi; CLI 000300 mặc định n 16, hợp lệ, wall ngoài 98,6 s. Tag cục bộ `C1`.
- Lưu ý đánh đổi: bản mới dùng gần hết ngân sách (wall TB 97,6 s vs 61,4 s). Theo đề, WA bằng nhau thì nhanh hơn thắng; WA chỉ phụ thuộc
  n ⇒ khi nhiều đội cùng n, thời gian quyết định. Cân nhắc sau: dừng sớm khi R&R không cải thiện lâu (cần đo, không đoán).
- Holdout150 từ giờ coi là "đã dùng"; quyết định vòng 2 dùng `dev2`, xác nhận cuối bằng `holdout2`.

### 2026-12-14/15 · Phản biện sau C1 + E15-proto · engine sparrow (R10) — **SƠ BỘ, chờ A/B Kaggle**
- **Chẩn đoán (cục bộ, 6 ca dev2, -v, có thêm g_runs/t_gbest/rr_*):** mỗi worker chỉ chạy **1–2 lượt greedy** trong 40 s và
  R&R thử 2–9 lần. Tìm kiếm rất nông vì mỗi lần đặt mảnh là nhiều phép numpy/shapely ở Python ⇒ tinh chỉnh vòng 2
  (res, greedy_frac, vùng ruin) chỉ đẩy được vài bộ. Câu hỏi đặt lại: có bộ máy va chạm nhanh hơn hàng bậc đã kiểm chứng không?
- **Nguồn:** sparrow (R10, SOTA strip packing bất quy tắc, MIT) + jagua-rs (MPL-2.0) qua spyrrow 0.10.0 (MIT, wheel PyPI).
  Thể lệ Điều 9 cho phép thư viện/mã nguồn mở có giấy phép phù hợp, phải khai báo (AI_DISCLOSURE / README).
- **Quy đổi:** knapsack → chuỗi bài toán quyết định: với n, strip packing cao W, demand = n·quantity; khả thi nếu chiều dài
  ≤ L. Leo thang n (bắt đầu 0,5·UB, bước thích nghi n·L/w), tiến trình con gửi lời giải khả thi đầu tiên ≤ L, cha kiểm
  validator strict rồi chuyển n + 1. Tròn → 64-giác ngoại tiếp. Trần 3.000 mảnh (train tối đa 1.428) ⇒ vượt thì đường cũ.
  Thiếu spyrrow / lỗi ⇒ đường cũ. Bật bằng `--override '{"engine": "sparrow"}'` (mặc định CHƯA đổi).
- **Kết quả cục bộ (i5-1135G7, 95 s, 1 seed; bản cũ chạy 2 ca song song lúc chẩn đoán nên so sánh chưa công bằng):**
  6/6 ca tăng: 6→7, 16→17, 9→10, 13→14, 26→28, 30→31 (tổng 100 → 107), mọi lời giải strict hợp lệ.
  Lần nâng n thành công cuối ở giây 14–47; n + 1 thất bại với chiều dài khả thi ngắn nhất còn > L 1,5–5,9%
  (6.295 / 6.354 / 6.092 mm) ⇒ 50–80 s cuối không mua thêm bộ. Hướng tiếp: (a) tăng mật độ mỗi bước (E16: góc xoay,
  tham số mẫu), (b) dừng sớm khi vô vọng (tiêu chí phụ thời gian chạy).
- **E15 (Kaggle khiemvn, 3 kernel × 20 ca dev2, A = C1 mặc định vs B = sparrow, @100 s, AB/BA):** đang chạy từ 23:59.

### 2026-12-15 · E14 · dev2 (60), `inc` vs `inc + rr`, Kaggle CPU @100 s, AB/BA — rr đóng góp nhỏ
- n 1.018 → 1.019 (+1; 1 thắng / 0 thua / 59 hòa; p = 1); 60/60 hợp lệ; wall max 97,7 / 98,1 s.
- Khớp E12 (+2/60): phần tăng của C1 gần như hoàn toàn từ `inc`. Giữ `rr` (không hại, đôi khi +1), nhưng không đầu tư thêm
  vào hướng tinh chỉnh R&R raster — xem E15/E16 (sparrow) cho hướng chính.

### 2026-12-15 · E16 · biến thể góc xoay cho sparrow (cục bộ; n = n_đạt + 1 cố định, 40 s, đo chiều dài strip; 4 ca dev2 × 2 seed)
| ca (n) | free | ortho4 | mrr4 | mix8 | deg45 (1 seed) | deg180 (1 seed) |
|---|---|---|---|---|---|---|
| 266 (18) | 6.314 | 6.153 | 6.185 | **6.121** | 6.306 | 6.567 |
| 590 (15) | 6.453 | 6.330 | **6.251** | 6.284 | 6.380 | 6.563 |
| 923 (32) | 6.161 | 5.879 | **5.822** | 5.897 | 6.071 | 6.021 |
| 040 (8)  | 6.594 | 6.490 | 6.462 | **6.443** | 6.586 | 6.472 |
- Giới hạn góc thắng xoay tự do ở **mọi** ca/seed (ortho4 8/8; mrr4, mix8 cũng vậy), ngắn hơn 1,4–5,5%. Nhiễu seed ~0,4–1%.
  Giải thích: 56% mảnh train đã nằm theo trục (hộp bao trục ≤ 1,01 × hộp bao nhỏ nhất); xoay liên tục làm loãng lấy mẫu.
- mrr4 vs ortho4: −0,5% trung bình, 3/4 ca — trong nhiễu ⇒ bằng chứng yếu; chọn mrr4 vì có cơ sở hình học (căn hộp bao
  nhỏ nhất, trùng ortho4 với mảnh đã nằm theo trục). Engine: tham số `sp_orient` (mặc định `mrr4`).
- Ladder cục bộ 923 với mrr4: **33 bộ** (C1 30, sparrow-free 31).
- E17 (Kaggle nguyenminhtric, 2 × 30 ca dev2): sparrow-free vs sparrow-mrr4 — đẩy 00:37.
- Rủi ro overfit: chọn trên 4 ca dev2 ⇒ phải xác nhận trên holdout2.

### 2026-12-16 · E16b · Song song nhiều seed (`o4x2` / `o4x4`, cục bộ, 4 ca dev2, seed 0, 40 s) — **REJECT**
- Artifact: `results/exp/E16_sparrow_params.jsonl` (8 dòng mới so với `ortho4` 1×4 luồng seed 0):
  - `set_000040` (n=8): `ortho4` **6.482,5** vs `o4x2` 6.581,6 vs `o4x4` 6.697,1
  - `set_000266` (n=18): `ortho4` **6.141,9** vs `o4x2` 6.189,6 vs `o4x4` 6.197,1
  - `set_000590` (n=15): `ortho4` **6.318,3** vs `o4x2` 6.341,0 vs `o4x4` 6.417,6
  - `set_000923` (n=32): `ortho4` **5.877,6** vs `o4x2` 5.913,8 vs `o4x4` 5.966,4
- **REJECT** tách nhân cho nhiều tiến trình song song ở 40 s: 1 tiến trình sparrow dùng đủ 4 luồng thắng cả `o4x2` (2×2w) và `o4x4` (4×1w) trên **4/4 ca** (ngắn hơn 0,4–3,2%). Giữ 1 tiến trình `num_workers = cpu_count` trong mỗi bước ladder.

### 2026-12-16 · E15 · `C1` vs `sparrow-free`, dev2 (60 ca) @100 s, Kaggle CPU (khiemvn, Xeon 2,2 GHz 4 vCPU, AB/BA) — **THẮNG ÁP ĐẢO**
- Run: `results/runs/E15_A_c1_dev2_t100` vs `results/runs/E15_B_sparrow_dev2_t100` (gộp từ 3 kernel `p1/p2/p3`).
- Kết quả:
  - n strict: **1.019 → 1.073 (+54, +5,3%)**; thắng **45** / thua **1** (`set_000957`: 27→26) / hòa 14; sign test **p < 0,0001**.
  - WA_strict: **145.570.787,78 → 120.897.927,61 mm² (−16,95%)**.
  - Hợp lệ: **60/60** cả hai; timeout: **0/0**; wall max 98,1 / 98,2 s; RSS đỉnh **1.733 MB → 298 MB** (giảm gần 6×).
- Kiểm tái lập giữa hai tài khoản: `E15_B` (khiemvn) vs `E17_A` (nguyenminhtric), cùng cấu hình `sparrow-free`: n 1.073 vs 1.075 (khác 4/60 ca ±1, do dừng theo thời gian thực).

### 2026-12-16 · E17 · `sparrow-free` vs `sparrow-mrr4`, dev2 (60 ca) @100 s, Kaggle CPU (nguyenminhtric, 4 vCPU, AB/BA) — **THẮNG TUYỆT ĐỐI**
- Run: `results/runs/E17_A_spfree_dev2_t100` vs `results/runs/E17_B_spmrr4_dev2_t100` (gộp từ 2 kernel `h1/h2`).
- Kết quả:
  - n strict: **1.075 → 1.111 (+36, +3,3%)**; thắng **29** / thua **0** / hòa 31; sign test **p < 0,0001**.
  - WA_strict: **120.071.798,53 → 107.898.189,22 mm² (−10,14%)**.
  - Hợp lệ: **60/60** cả hai; timeout: **0/0**; wall max 98,3 / 98,2 s; RSS đỉnh 312 / 314 MB.
  - So chéo `E15_A (C1)` vs `E17_B (sparrow-mrr4)` trên cùng `dev2`: **1.019 → 1.111 (+92 bộ, +9,0%)**, **57 thắng / 0 thua / 3 hòa** (`set_000233`, `set_000512`, `set_000957`); hiệu suất sử dụng vải TB **73,04% → 80,02%** (min 74,96%, max 85,02%), tổng WA giảm **−25,88%**.
- **Chẩn đoán sâu trace của E17_B (`sparrow-mrr4`) — phát hiện nút thắt lớn mới:**
  1. **Nút thắt chia pha 80/20 (`early_termination=False`):** nhiều ca đạt bước cuối ở **81–97 s** (`set_000792` 97,3 s, `000884` 94,9 s, `000240` 91,7 s, `000328` 90,4 s) và **25/59 ca thất bại có `wmin_fail ≤ 6.180 mm`** (trong đó **9 ca chỉ thừa ≤ 1%**, sát nhất `set_000737` = **6.003,9 mm (+0,06%)** ở `t = 97,1 s`, `set_000170` = 6.017,6 mm ở `95,6 s`). Nguyên nhân: `sparrow_engine.py` đặt `early_termination=False, total_computation_time=remaining`, nên sparrow chờ đủ **80% thời gian còn lại** mới kết thúc Exploration để vào Compression (nơi thực sự ép chiều dài dưới 6.000 mm) ở khoảng giây ~80–97!
  2. **Độ phình bảo thủ kép:** `sep = 1.02` (+0,02 mm khi EPS = 1e-6) + `poly_simpl_tolerance = 0.001` (mặc định sparrow, phình đa giác tối đa 0,1% diện tích) có thể đang làm mất các ca sát nút 6.003–6.050 mm.
  3. **Audit độ bền biên (red-team `sparrow_engine.py`):**
     - `start_frac = 0.5` và bước nhảy thích nghi `int(n * L / w)` thiếu cơ chế lùi/nhị phân: nếu `n_start` bất khả thi (mật độ tối đa < 50%) sẽ đốt sạch 95 s rồi fallback C1 còn 0,5 s ⇒ `n = 0`; nếu bước nhảy nhảy vượt qua `n_opt` sẽ mất toàn bộ khoảng trung gian.
     - Hình tròn `r = 750` (sát `W = 1500`): 64-giác ngoại tiếp có đường kính `1501,8 mm > W` ⇒ đã tái hiện `RuntimeError: could not construct an initial placement` trong `spyrrow`.
     - Mảnh chỉ lọt ở góc chéo (không bội 90° quanh MRR): `mrr4` đơn thuần không chứa góc chéo; cần fallback/chuyển góc khi không dựng được hoặc warm-start sang `free`/`mix8`.
     - Đã kiểm thử thực tế `spyrrow 0.10.0`: đỉnh thẳng hàng chạy OK; `initial_solution` (warm-start từ nghiệm `mrr4` sang `free`) chạy OK (`248,46 → 203,09` trong 1 s).
- **Bước kế:** Đào sâu tối ưu + gia cố `sparrow_engine.py` (chia pha exploration/compression + early_termination / multi-phase / warm-start / `poly_simpl_tolerance` & `sep` / sửa lỗi biên) ⇒ A/B trên `dev2` (E18+) ⇒ xác nhận cuối cùng 1 lần trên `holdout2` ⇒ chốt `C2`.

### 2026-12-16 · E18-hardening · Audit đối kháng & sửa lỗi biên cho `sparrow_engine.py` + bảo mật web demo (commit 05286be) — **KEEP**
- Viết 12 test đối kháng (`tests/test_sparrow_hardening.py`) và phát hiện **2 lỗi ẩn nghiêm trọng** (đã vá + pass 142/142 test):
  1. **Mất chính xác `f32` khi tọa độ gốc lệch lớn (`+1e6, -2e6`):** `jagua-rs` dùng `f32` (~0,125 mm ULP ở mức `2e6`) khiến toàn bộ nghiệm bị `validator.check` strict từ chối (`n_strict = 0`). **Vá:** `item_shape()` đưa mọi đa giác về tâm `(0, 0)` ở `float64` trước khi nạp vào `spyrrow`.
  2. **Mảnh tí hon (`UB × per_set >> MAX_ITEMS`):** kiểm tra `max(1, int(start_frac * ub)) * per_set > MAX_ITEMS` trả `None` trong < 1 ms để nhường đường `C1` (thay vì kẹt ở trần 3.000 mảnh).
  3. **Bẫy mật độ thấp (`max_n < 0,5·UB`) & nhảy overshoot:** thêm Pha A thăm dò có giới hạn thời gian + lùi tự động và Pha B thu hẹp khung / nhị phân `O(log)` khi bước nhảy `> lo + 1` thất bại.
  4. **Mảnh chỉ lọt góc chéo (không nằm trong `mrr4`) & tròn sát `W = 1500` (`r = 750`):** `orientations(..., L, W)` tự mở sang `free` nếu không góc rời rạc nào vừa tấm; `_has_oversized_circle` phát hiện tức thì `r = 750` để nhường `C1`.
  5. **Web demo (`web/server.py`, `app.js`, `index.html`):** sửa XSS SVG/tooltip, từ chối JSON `NaN`, khóa 1 job tối ưu mỗi lúc (`429`), bỏ Google Fonts để chạy offline, đổi nhãn "checker chính thức" → "validator hình học".

### 2026-12-16 · E18b & E18c · Khảo sát có kiểm soát 15 biến thể sparrow trên 12 ca sát nút `dev2` @ 60 s (Kaggle Xeon 4 vCPU, 192 lượt chạy)
- Artifact: `results/exp/E18b_sweep.jsonl` (`khiemvn`, 108 lượt) và `results/exp/E18c_sweep.jsonl` (`nguyenminhtric`, 84 lượt). **192/192 hợp lệ khe** (`valid_gap = True`).
- **E18b (so với `v0_base`: `mrr4, sep=1.02`, MeanW 6.057,35 mm, 2/12 đạt ≤ 6.000):**
  - `v2_conc` (`sep=1.005, conc=(0.01,0.01)`): **6.042,14 mm (−15,21 mm, 7W/5L, 3/12 đạt, MinGap 1,00437)** — **#1 MeanW**.
  - `v1_sep` (`sep=1.005`): **6.043,96 mm (−13,39 mm, 6W/6L, 4/12 đạt, MinGap 1,00472)** — **#1 số ca vượt 6.000**.
  - `v7_poly002` (`poly_simpl=0.002`): 6.070,57 (+13,23 mm, 5W/7L) — **REJECT**.
  - Toàn bộ nhánh cắt bớt thời gian `mrr4` để warm-start `free` (`v3_ws_free` +8,6, `v5_ws_free_et` +13,6, `v8_coarse_to_exact` +16,4, `v4_ws_free_conc` +17,9) và `v6_mrr4_restart` (+76,1 mm, 2W/10L) đều **thua `v0_base`** ⇒ **REJECT** giả thuyết warm-start/restart cắt ngang Exploration (Exploration của sparrow tỉ lệ siêu tuyến tính với thời gian liên tục).
- **E18c (so với neo chung `c0_anchor = v2_conc`: MeanW 6.060,78 mm, 0/12 đạt):**
  - `c3_fast_sep` (`iter_no_imprv_limit=120, strike_limit=2`): **6.049,72 mm (−11,05 mm, 6W/5L, 1/12 đạt, MinGap 1,00454)** — **#1 MeanW E18c**.
  - `c2_split65_35` (65% explore / 35% compress): **6.056,10 mm (−4,68 mm, 7W/4L, 2/12 đạt, MinGap 1,00448)** — **#1 tỉ lệ thắng/thua**.
  - `c6_ws_80_20_exact`: 6.058,09 (−2,69 mm nhưng 3W/9L, thua đa số ca) — **REJECT**.
  - `c4_samp_hi` (80/40): 6.061,21 (+0,44 mm, 6W/6L) — trung tính, bỏ.
  - `c5_ws_50_50_exact`: +29,13 mm (3W/8L) — **REJECT**.
  - `c1_mix8`: **+31,89 mm (3W/9L, 0/12 đạt)** — **REJECT** (xác nhận `mrr4` vượt trội `mix8`).

### 2026-12-16 · E18-wall-reclaim · Phát hiện đệm mép vải `2 × sep` của `jagua-rs` — **KEEP (đưa vào E19)**
- Từ ca bất thường `set_000233` ở E18c (`sol.width = 6.001,0 mm` nhưng `validator` báo hợp lệ `≤ 6.000 mm`), đo trực tiếp tọa độ thật của `jagua-rs` với `sep = 1,02 / 10,0 / 1,005`:
  - `jagua-rs` chừa trọn **`1,0 × sep` ở cả 4 mép biên** (`min_x ≈ sep`, `max_x ≈ sol.width − sep`, `min_y ≈ sep`, `max_y ≈ H − sep`), tức lãng phí **`2 × sep` (~2,04 mm)** theo cả `W` (tương đương ~8,2 mm chiều dài) lẫn `L` (~2,04 mm) dù đề bài cho phép mảnh chạm mép vải.
- **Vá chính xác trong `sparrow_engine.py` (`wall_reclaim = True`):**
  1. Truyền `strip_height = W + 2·sep − 0,004` (dùng trọn khổ `W` trừ 0,004 mm chống nhiễu `f32`).
  2. Trong `pump()`, tính trực tiếp `real_span = (max_x − min_x, max_y − min_y)` của mảnh thật ngay khi `sol.width ≤ L + 2·sep + 4`, gửi `feas` ngay khi `real_span ≤ (L, W)`.
  3. `build_output(..., anchor_origin=True)` tịnh tiến cứng toàn bộ bố cục về sát `(0, 0)` (bảo toàn 100% khoảng cách cặp và phép xoay cứng) rồi luôn kiểm bằng `validator.check` strict.
- Kiểm chứng cục bộ trên `set_000233` (n=17, 3 s): `span_y = 1.499,9917 ≤ 1.500`, `span_x` giảm `6.406,9 → 6.328,7 mm`, `validator` strict 0 lỗi.
- **Bước kế (E19a + E19b, chạy song song 2 tài khoản Kaggle, mỗi thí nghiệm = 1 tài khoản, đủ 60 ca `dev2` @ 100 s AB/BA):**
  - **E19a (`khiemvn`, 3×20 ca):** A = chuẩn `E17_B` (`mrr4, sep=1.02, wall_reclaim=False`) vs B = `v2_geom` (`mrr4, sep=1.005, wall_reclaim=True, conc=[0.01,0.01]`).
  - **E19b (`nguyenminhtric`, 3×20 ca):** A = `v2_geom` vs B = `v2_tuned` (`v2_geom` + `expl_frac=0.65, iter_lim=120, strike_lim=2`).

### 2026-12-16 · E19a & E19b · Xác nhận ghép cặp AB/BA trên đủ 60 ca `dev2` @ 100 s (Kaggle Xeon 4 vCPU) — **CHỐT `v2_geom` ĐỂ CHẠY HOLDOUT2**
- **E19a (`khiemvn`, `E19a_A_e17base_dev2_t100` vs `E19a_B_v2geom_dev2_t100`):**
  - `E17_B base` (trên mã đã gia cố): n = **1.112**, WA_strict = 107.300.082,29 mm² (khớp sát E17_B cũ 1.111 ⇒ gia cố không hồi quy).
  - **`v2_geom`** (`mrr4, sep=1.005, wall_reclaim=True, conc=(0.01,0.01)`): n = **1.117 (+5 bộ)**, **6 thắng / 1 thua (`set_000808`: 24→23, còn cách 6,6 mm) / 53 hòa**, p = 0,125; WA_strict = **105.378.531,39 mm² (−1,92M mm², −1,79%)**; hiệu suất TB **80,49%**; 60/60 hợp lệ; 0 timeout; wall max 98,2 s; RSS đỉnh 312 MB.
  - So chéo với `C1` (`E15_A`, n = 1.019): **1.019 → 1.117 (+98 bộ, +9,6%)**, **56 thắng / 0 thua / 4 hòa**, WA giảm **−27,6%**, hiệu suất TB **73,04% → 80,49%**.
- **E19b (`nguyenminhtric`, `E19b_A_v2geom_dev2_t100` vs `E19b_B_v2tuned_dev2_t100`):**
  - `v2_geom` (lặp độc lập trên tài khoản khác): n = **1.116**, WA_strict = 105.726.971,54 mm² (80,42%), `set_000808` đạt 24 bộ ở 56,7 s — độ tái lập rất cao (1.117 vs 1.116).
  - `v2_tuned` (`+ expl_frac=0.65, iter_lim=120, strike_lim=2`): n = **1.111 (−5 bộ)**, **1 thắng / 6 thua / 53 hòa**, WA_strict = 107.171.280,37 mm² ⇒ **REJECT `v2_tuned`** (ở ngân sách 100 s, lịch 80/20 và separator mặc định của sparrow vượt trội).
- **Audit toàn bộ 120 file output của `v2_geom` (`E19a_B` + `E19b_A`):**
  - **120/120 hợp lệ strict**, **0** ứng viên `feas` bị validator từ chối bên trong ladder.
  - Khoảng cách cặp nhỏ nhất toàn cục: **`1,004445 mm`** (lớn hơn `EPS = 1e-6` hơn 4.400 lần).
  - Biên tọa độ toàn cục: `x ∈ [0,000500, 5999,876942]`, `y ∈ [0,000500, 1499,996760]` (tận dụng 99,9998% khổ vải `W = 1500 mm`, không vi phạm biên).
- **Quyết định:** Freeze ứng viên **`C2` = `v2_geom`** (`engine="sparrow", sp_orient="mrr4", sp_sep=1.005, sp_wall_reclaim=True, sp_conc=[0.01,0.01]`, giữ `inc=True, rr=True` làm fallback). Tiến hành **E20: xác nhận cuối cùng 1 lần duy nhất trên `holdout2` (152 ca, chưa đụng)** so ghép cặp `C1` vs `C2` @ 100 s trên `khiemvn` (4 kernel × 38 ca).

### 2026-12-16 · S2-01 · Kiểm tra trùng họ đường viền giữa các split (`splits.json`)
- Quét 442 file thuộc `legacy20 / dev / holdout / dev2 / holdout2` bằng canonical shape fingerprint (`(số đỉnh, diện tích làm tròn 1 mm², chu vi làm tròn 1 mm)`):
  - **442/442 bộ hoàn toàn độc nhất (0 trùng bộ)**.
  - Trong 1.787 fingerprint mảnh độc nhất của `holdout2`, chỉ **8 (0,4%)** xuất hiện ở `dev2` và **26 (1,5%)** ở bất kỳ split nào khác ⇒ `holdout2` có độ độc lập hình dạng rất cao.

### 2026-12-16 · E20 · HOLDOUT2 (152 ca, dùng 1 lần duy nhất): `C1` vs `C2` (`v2_geom`), Kaggle CPU `khiemvn` @ 100 s AB/BA — **ĐẠT GATE ⇒ CHỐT MẶC ĐỊNH `C2`**
- Run: `results/runs/E20_A_c1_holdout2_t100` vs `results/runs/E20_B_c2_holdout2_t100` (gộp từ 4 kernel `p1/p2/p3/p4`, mỗi kernel 38 ca, Xeon 2,2 GHz 4 vCPU).
- Kết quả:
  - **Hợp lệ strict / timeout:** **152/152** và **0 timeout** ở cả hai nhánh.
  - **Tổng `n_strict`:** `2.661 →` **`2.900` (+239 bộ, +8,98%)**.
  - **Tổng `WA_strict`:** `369.517.592,38 →` **`276.031.767,41 mm²` (−93.485.824,97 mm², −25,30%)**.
  - **Thắng / Thua / Hòa:** **`143 thắng / 0 thua / 9 hòa`**, sign test **`p < 1e-40`**.
  - **Hiệu suất sử dụng vải TB:** `72,99%` (min 63,37%, max 85,36%) → **`79,82%`** (min 72,42%, max 85,97%, tăng +6,83 điểm %).
  - **Thời gian end-to-end:** `C1` mean 97,63 / p95 97,95 / max 98,14 s; `C2` mean 97,96 / p95 98,17 / max **98,37 s** (dư ~21,6 s dưới giới hạn cứng 120 s).
  - **RSS đỉnh:** `1.946,1 MB →` **`380,1 MB`** (**giảm 5,1× RAM**).
- **Audit độc lập toàn bộ 152 output `C2` trên `holdout2`:**
  - **152/152 hợp lệ strict**, **0** ứng viên `feas` bị validator từ chối trong ladder.
  - Khoảng cách cặp nhỏ nhất toàn cục: **`1,004097 mm`** (`set_000825.json`, >4.000× trên `EPS = 1e-6`).
  - Biên tọa độ toàn cục: `x ∈ [0,000500, 5999,952087]`, `y ∈ [0,000500, 1499,996697]`.
- **Quyết định chốt `C2`:**
  - Đổi `DEFAULT_CFG` trong `solver.py` sang `C2` (`engine="sparrow", sp_orient="mrr4", sp_sep=1.005, sp_wall_reclaim=True, sp_conc=[0.01,0.01], inc=True, rr=True`).
  - Thêm fail-fast `import spyrrow` ở đầu `ladder()` (< 1 ms fallback về `C1` nếu thiếu gói) + test mô phỏng thiếu `spyrrow` (`test_cli_fallback_to_c1_when_spyrrow_missing`).
  - Cập nhật `requirements.txt` (`spyrrow==0.10.0`), `README.md`, `AI_DISCLOSURE.md` (khai báo MIT `sparrow`/`spyrrow`, MPL-2.0 `jagua-rs`), `thuyet-minh.md`, `06`/`07`.
  - Holdout2 từ giờ coi là đã dùng. Chạy toàn bộ `pytest` + tag cục bộ `C2`.

---

### 2026-12-16 · C2.1 (`c156974`) · Cứng hóa vòng đời tiến trình, IPC không chặn, HMAC-SHA256 & chia tập mới `dev3`/`holdout3` — **KEEP**
- **Động lực:** Vòng phản biện độc lập trên `C2` (`b0b4f4a`) + review chặt từ Codex cho thấy cần khóa tuyệt đối rủi ro treo/mất incumbent trước khi mở rộng sang tối ưu hình học sâu hơn.
- **Thay đổi cốt lõi (`solver.py`, `sparrow_engine.py`, `tests/test_c21_lifecycle.py`):**
  1. Đồng hồ `time.monotonic()` thống nhất cha–con và mốc deadline tuyệt đối trên mọi tiến trình con.
  2. Kênh IPC `Pipe(duplex=False)` + luồng đọc daemon trên tiến trình cha; chủ sở hữu phát tin đơn nhất + `pq.drain()` cuối; bảo toàn bất biến `incumbent` trước mọi lỗi ở lượt sau.
  3. Tiến trình `_BoundedValidator` cô lập + checkpoint đĩa có xác thực **HMAC-SHA256** (khóa ngẫu nhiên 256-bit theo PID+UUID) và giữ sẵn `verified_json` trong RAM cho `dump()` nguyên tử (~8 ms).
  4. Tạo 2 split hoàn toàn mới không giao với `dev2`/`holdout2` (`benchmarks/splits.json`): **`dev3` (60 ca)** để nghiên cứu & sàng lọc, và **`holdout3` (150 ca)** để xác nhận một lượt. Bổ sung `experiments/e21_fixed_n_replay.py` và `DEV3_FRONTIER12` (`68762e0`).

### 2026-12-16 · E22a–d · Sàng lọc tham số `sparrow` & `sym_dedup` trên `DEV3_FRONTIER12` và `dev3[0:24]` (Kaggle Xeon 4 vCPU)
- **E22a (`DEV3_FRONTIER12`, 65 s × 2 seed, 120/120 hợp lệ):** thử `n_container_samples / n_focussed_samples`: `30/25` đạt `12/24` (vs `8/24` chuẩn `50/25`, `5W/1L`, med `−9,85 mm`), tốt hơn `30/15` (`9/24`), `25/15` (`11/24`), `20/15` (`8/24`).
- **E22b (`DEV3_FRONTIER12`, 65 s × 2 seed, 120/120 hợp lệ):** `conc=None` nâng chuyển đổi biên lên `10/24` vs `5/24` (`5W/0L`); `ps=0.0005 + conc=None` đạt `10/24` (`6W/1L`).
- **E22c (`dev3[0:24]` @ 100 s AB/BA):** `25/15 + sym_dedup` vs `C2.1` = **`2W/0L/22T` (+2 bộ, `ΔWA = −1,34%`)**.
- **E22d (`dev3[0:24]` @ 100 s AB/BA):** `30/15 + sym_dedup + ps=0.0005` vs `C2.1` = `2W/2L/20T` (+0 bộ, `ΔWA = +0,32%`) — tín hiệu cảnh báo cho `ps=0.0005`.

### 2026-12-16 · `slp_rescue` (`0d9ea7c`, `87ea82d`) · Nén hậu xử lý **Trans-SLP / HiGHS `float64`** trong cửa sổ dự phòng — **KEEP**
- **Ý tưởng toán học:** Khi lượt biên `n = lo + 1` của `sparrow` hết giờ mà sát nút (`L < real_span_x <= L + 45 mm`), chạy quy hoạch tuyến tính tuần tự tịnh tiến (`Trans-SLP`, SciPy **HiGHS** sparse LP ở `float64`) để đẩy từng mảnh theo hướng giảm chiều dài `W_strip` trong khi giữ cứng khe `≥ 1,0 mm` và biên `[0, L] × [0, W]`, rồi xác minh lại 100% bằng `validator.check()` strict.
- **Thiết kế kỹ thuật (`slp_rescue.py`, `sparrow_engine.py`, `tests/test_slp_rescue.py`):**
  - 3 kênh bắt ứng viên sát nút cô lập (`uneval_feas` / `invalid_feas` với nắp mềm `slp_cap_frac=0.25` theo `slp_avail` / `near_clean`), gộp sự kiện `near` (tối đa 1/lô), nạp trễ `warmup_slp()` để không tốn giờ ở bước dễ.
  - Pha rộng `STRtree.query(predicate=None)` thuần hộp bao theo lô `QUERY_CHUNK=256` + `dwithin`/`shortest_line` lô `4096` + cắt nhanh `MAX_CHECK_PAIRS=60000` (cắt trong `32 ms` trên `N=1400` mảnh chồng đè); backtrack chọn lọc theo `bad_nodes`, đồng bộ `0-ULP` `built_dx/built_dy`, dung sai vi bước `1e-7`.
  - **4 vòng phản biện đối kháng không ngữ cảnh liên tiếp** (`R1 → R4` ⇒ **`APPROVED 0 CRITICAL / 0 HIGH`**), bộ test tăng lên **170/170 PASS**.

### 2026-12-16 · E23a–d · Ghép cặp AB/BA trên đủ 60 ca `dev3` @ 100 s (Kaggle Xeon 4 vCPU)
- **E23a (`C2.1` vs `C3a` = `30/25 + sym_dedup + conc=None + slp 1.8s`):** `60/60` hợp lệ, `0` TO, `1.116 → 1.118` (**+2 bộ**, `3W/1L/56T`, `ΔWA = −0,77%`, tied fail-w `−15,28 mm`); `slp_rescue` cứu **+3 bộ** (`set_000172`, `set_000454` `−12,50 mm`, `set_000562` `−9,44 mm`); lõi `C3a_core` = `1.115 (−1)`.
- **E23b (`C2.1` vs `C3b` = `C3a + ps=0.0005`):** `1.113 → 1.115` (+2 bộ, `6W/4L`), thua trực tiếp `C3a` `0W/3L` ⇒ **REJECT `ps=0.0005`** (giữ `0.001`).
- **E23c (`C2.1` vs `C3c` = `30/25 + sym_dedup + conc=[0.01,0.01] + slp 2.4s`):** `60/60` hợp lệ, `0` TO, `1.111 → 1.115` (**+4 bộ**, `6W/2L/52T`, `ΔWA = −1,12%`, tied fail-w `−19,07 mm`); lõi `C3c_core` = `+3`, `slp_rescue` = `+1` (`set_000172` `−15,42 mm` trong `1,28 s`).
- **E23d (đối đầu trực tiếp 60 ca `dev3`: `C3c` vs `C3a`):** `C3c` (`conc=[0.01,0.01]`) thắng `C3a` (`conc=None`) **`1.118` vs `1.117`** (`2W/1L`, lõi `1.118` vs `1.115`) ⇒ **REJECT `conc=None`**, giữ `conc=[0.01,0.01]`. Đóng băng ứng viên đầu tiên `C3` (`4b161d5`) để kiểm chứng một lượt trên `holdout3`.

### 2026-12-16 · E24 · HOLDOUT3 (150 ca unseen, chạy 1 lần): Frozen `C2` (`b0b4f4a`) vs Frozen `C3` (`4b161d5`) @ 100 s AB/BA — **BÁC `n_cont=30` & PHÁT HIỆN MẤT `−1,64 s` HẠ TẦNG**
- **Kết quả trung thực:** `150/150` vs `150/150` hợp lệ strict, `0` timeout (`C2` wall max `98,19 s` / med `97,97 s`; `C3` wall max `99,08 s` / med `96,97 s`, RSS max `428 MB`). Tổng `n_strict`: **`2.827 → 2.827` (+0 bộ, `9W/9L/132T`, `ΔWA = +232.449 mm² / +0,09%`)** ⇒ **KHÔNG CHỐT `C3` (`4b161d5`)**.
- **Phân tích nguyên nhân gốc (chính xác từng thành phần):**
  1. **`slp_rescue` tổng quát hóa xuất sắc: `+6` bộ nguyên / `0` thua** (`000369`, `000412`, `000634`, `000724`, `000879`, `000928`; 3 thắng trực tiếp + 3 cứu hòa).
  2. **`sym_dedup` tổng quát hóa dương mạnh:** trên 99 ca có mảnh đối xứng quay, `C3` đạt **`7W/3L (+4 bộ)`**; trên 51 ca bất đối xứng (nơi `sym_dedup` không tác động), `C3` thua **`2W/6L (−4 bộ)`** (`C3_core = −5`).
  3. **Hai nguyên nhân khiến `C3_core` lỗ `−6` bộ so với `C2` (`b0b4f4a`):**
     - **Overfit tham số `sp_n_cont_samp=30` trên `dev3`:** làm giảm chất lượng tìm kiếm `sparrow` trên tập unseen bất đối xứng (`−5` bộ trên 51 ca, tied fail-w xấu hơn `+7,50 mm` med) ⇒ **REJECT hoàn toàn `n_cont=30`**, trả về mặc định `50/25`.
     - **Thiệt `−1,64 s` giờ chạy `spyrrow` mỗi ca so với `C2` (`b0b4f4a`):** `C3` khởi động đồng bộ `_BoundedValidator` trước Pha A (`+0,62 s` trễ đầu) và dừng `sp_hard=96,5 s` so với `C2` (`med t_end = 97,20 s`, thiệt `−1,02 s` cuối). Hai ca thua (`000646` ở `93,3 s`, `000874` ở `92,6 s`) xảy ra đúng sát cuối giờ.

### 2026-12-16 · C3.1 (`927d572`) · Hoàn nguyên `n_cont=30`, thu hồi trọn `1,6 s` giờ chạy `spyrrow` & cứng hóa 2 vòng kiểm toán — **KEEP**
- **Thiết kế tối giản bảo thủ (loại `n_cont=30`):** CHỈ giữ các đóng góp toán học chính xác (`sp_sym_dedup=True`, `sp_slp_rescue=True` với `sp_slp_max_s=1.8`, cùng nền cứng hóa `C2.1`); hoàn nguyên `n_container_samples=50` mặc định của `sparrow`.
- **Thu hồi `~1,6 s` cho `spyrrow`:**
  1. Tiền xử lý in-process (`~25 ms`) có rào cản an toàn `_is_fast_prep_safe()` (`<= 1000` tổng đỉnh, `<= 256` đỉnh/mảnh, `<= 64` mảnh, tọa độ thường `<= 1e9`, `int.bit_length() <= 40` — phủ **1000/1000** bộ dữ liệu thật; mọi đa giác răng lược/số nguyên lớn đẩy về tiến trình cô lập `val_client.prep()` kill cứng được; bỏ hoàn toàn GEOS `_ub_inflated_est` in-process).
  2. Khởi động `_BoundedValidator` bất đồng bộ song song với bước `_child` đầu tiên (tôn trọng `strict_deadline=True`).
  3. Thay khớp dịch vòng $O(k^2)$ trong `_exact_rotational_symmetry()` bằng **KMP tuyến tính $O(k)$** (đã differential fuzz `5.000/5.000` ca khớp 100%).
  4. Hàm `_sparrow_deadlines()` đơn điệu nghiêm ngặt trên mọi `(time_limit, reserve)`: tại `(100, 3.0)` cấp `sp_hard=97,45 s < sp_join=97,75 s < sp_rescue=99,35 s < close<=99,43 s < recover=99,55 s < dump=99,90 s` (chừa `>= 0,12 s` cho `_recover_from_disk()`, tôn trọng `reserve > 3,05`).
- **Kiểm toán độc lập 2 vòng (`Cold-Eyed C3.1 Diff Auditor R1 → R2`):** R1 phát hiện `1 CRITICAL / 2 HIGH / 2 MEDIUM / 2 LOW` (comb GEOS buffer in-process, `O(k^2)` sub-ULP `10**100`, `close_dl == recover_dl`, `strict_deadline` respawn, custom `reserve`), toàn bộ đã vá + viết 6 test hồi quy; R2 kết luận **`APPROVED (0 CRITICAL / 0 HIGH)`** + đánh bóng nốt `M1/M2/L1/L3`. Bộ `pytest -m "not slow"` đạt **`176/176` PASS** (`89,94 s`).

### 2026-12-17 · E25 · Đánh giá hồi quy ghép cặp trên 152 ca `holdout2` (0 trùng `dev3`/`holdout3`, nhưng `holdout2` đã từng dùng ở E20): Frozen `C2` (`b0b4f4a`) vs Frozen `C3.1` (`927d572`) @ 100 s AB/BA — **CHỐT MẶC ĐỊNH AN TOÀN `C3.1` (CẦN XÁC NHẬN ĐỘC LẬP TRÊN TẬP MỚI)**
- **Thiết kế:** 8 kernel × 19 ca trên 4 tài khoản Kaggle CPU Xeon 4 vCPU (`khiemvn`, `nguyenminhtric`, `nguyenky2k6`, `namle90`), xác minh SHA-256 cho cả 2 nhánh, ghép cặp AB/BA xen kẽ cùng worker, **0 `--override`**. Lưu ý: `E20` (`WA 276,03M`) và `E25` (`WA 275,51M`) là **hai lần chạy độc lập** của `C2` (cùng tổng `2.900` bộ nhưng phân bố `n` từng ca khác nhau), không so chéo hai baseline này.
- **Kết quả định lượng:**
  - **Hợp lệ strict / timeout:** **`152/152`** và **`0` timeout** ở cả 2 nhánh; `0` dòng lỗi/checkpoint stderr trên toàn bộ 152 log `C3.1`; tái xác minh độc lập toàn bộ 152 file JSON đầu ra `C3.1` bằng `validator.py` trên máy cục bộ đạt **`152/152` hợp lệ strict**.
  - **Tổng `n_strict`:** `2.900 →` **`2.904` (+4 bộ)** (`9W / 5L / 138T`, phép kiểm dấu hai phía **`p = 0,424`** — hướng dương nhưng chưa đủ ý nghĩa thống kê độc lập từ sign test).
  - **Tổng `WA_strict`:** `275.506.830,0 →` **`274.289.962,6 mm²` (−1.216.867,4 mm², −0,442%)**.
  - **Hiệu suất sử dụng vải TB:** `79,86%` (`72,42–85,97%`) → **`79,95%`** (`72,42–87,81%`).
  - **Thống kê phụ đối đầu từng ca (`WA+time`):** `133W / 19L` do `wall med = 97,86 s` vs `C2` `97,99 s` (chênh `0,13 s`, max `99,39 s`, RSS max `473,5 MB`). *(Lưu ý: xếp hạng chung của đề so **tổng `WA_strict`** trước, chỉ so thời gian khi tổng `WA` chênh `< 0,01 mm²`.)*
  - **Xác nhận cân bằng giờ chạy `spyrrow`:** `spawn_requested` đầu tiên `med = 0,025 s` (giảm từ `0,62 s`), `sparrow.t` `med = 97,09 s` so với `C2` `97,10 s` (cân bằng `0,01 s`).
  - **Đóng góp từng thành phần đều dương:**
    - `C3.1_core` (không tính `slp_rescue`): **`+1` bộ** (`2.900 → 2.901`, chấm dứt hoàn toàn khoản lỗ `−6` của `C3`).
    - `sym_dedup` trên 98 ca đối xứng: **`6W/4L (+2 bộ, core=+2)`**, tied fail-w `−1,83 mm` med.
    - 54 ca bất đối xứng: **`3W/1L (+2 bộ)`** (đảo ngược hoàn toàn `2W/6L` của `C3` cũ).
    - `slp_rescue` (Trans-SLP/HiGHS): thử trên 15 ca sát nút ⇒ **cứu `+3` bộ nguyên / `0` thua** (`set_000045` `22→23` thắng trực tiếp, `set_000343` `23→24` cứu hòa, `set_000652` `38→39` thắng trực tiếp).
- **Tổng hợp lũy kế `slp_rescue` qua toàn bộ 602 lượt chạy Kaggle 100 s (5 nhánh trên 60 ca `dev3` ở `E23a–d` + 150 ca `holdout3` ở `E24` + 152 ca `holdout2` ở `E25`):** **`602/602` hợp lệ strict, `0` timeout, `0` crash, `+16` bộ nguyên cứu được / `0` ca thua** *(lưu ý `E23a–d` là 5 nhánh lặp trên cùng 60 ca `dev3`, không phải 602 ca độc lập)*.
- **Quyết định:** Giữ `C3.1` (`927d572`) làm mốc an toàn hiện hành (do có đầy đủ cứng hóa vòng đời/HMAC + cải thiện hướng dương `WA −0,442%` + `slp_rescue` đơn điệu không thua ca nào), đồng thời tiến hành xác nhận độc lập trên tập mới chưa từng dùng và ablation cùng lõi `sparrow` trước hạn `20/12`.


### 2026-12-17 · Hoàn tất lộ trình 4 Trụ cột (`04fa744` → `7fb4b47` → `1ef0340` → `f2c0b93`) — **KEEP**
Thực hiện theo phản biện Ban Giám khảo của Codex CLI (`gpt-6.3-astra`), đào sâu dứt điểm từng trụ cột tới `0 CRITICAL / 0 HIGH`:

1. **Trụ cột 1 (`04fa744`, 2 vòng audit → `APPROVED 0/0/0`):** Tách `requirements-base.txt` / `requirements.txt` (`spyrrow==0.10.0`), bổ sung `THIRD_PARTY_NOTICES.md` (SBOM đầy đủ, `GEOS 3.14.1 LGPL-2.1-or-later`, `jagua-rs 2.0.0 MPL-2.0`), `scripts/smoke_check.py`, cập nhật `AI_DISCLOSURE.md` (Điều 10 + Luật AI 134/2025/QH15), xuất bản sao `Hồ sơ đăng ký IT Hackathon 2026 - Nhóm Tấc_v2.docx` ngoài repo.
2. **Trụ cột 2 (`7fb4b47`, 4 vòng audit → `APPROVED 0/0` + dọn nốt 2 MEDIUM):** Cứng hóa `validator.py` (2 chế độ `competition_strict` / `research`, `signed_area` & `fit_rigid` bất biến tịnh tiến, `STRtree` thuần hộp bao theo lô, `max_placements`, chẩn đoán `min_gap_exact` & `p1–p2`); thêm `geometric_solver.py` (`geo_hybrid=None`, thoát trước `import` trên `1.000/1.000` tệp `train` vì `len(pieces) > 1`, cô lập subprocess `TemporaryFile` stdin); chuẩn hóa `interfaces.py`; sinh bộ `gen_ood_suite.py` (83 ca, 9 họ).
3. **Trụ cột 3 (`1ef0340`, 2 vòng Chrome QA + 4 vòng audit → `APPROVED 0/0` + dọn nốt R4 polish):** Nâng cấp `nesting/web/` hoàn toàn offline bằng Python stdlib (`server.py`, `job_worker.py`), 4 màn hình (`Tối ưu`, `So sánh A/B`, `Kiểm định QA`, `Ước tính PPJ`), 3 kịch bản demo tự chứa xác thực SHA-256 (`slp_set_000045` `22→23`, `c1_vs_c31_set_000000` `26→29`, `qa_invalid_set_000000` 4 lỗi), hủy thật Win32 Job Object / POSIX `killpg`, cô lập `--check-worker` (`n_pl > 250` hoặc `tot_v > 128`), `rfile.read1`, chặn lone UTF-16 surrogate, `_StrictHeaderReader` (`obs-fold`/bare `\r`/`From `/HTTP/0.9), băm chuẩn chỉ trường hình học `{L, W, pieces}` bên trong `check_sem`. `11/11` `test_pillar3_web.py` PASS.
4. **Trụ cột 4 (`f2c0b93`, phản biện Codex CLI `GO WITH FIXES`):**
   - **Phân hoạch nguyên thành phần** (`make_splits4.py`, seed `20261217`) từ đủ **348 tệp chưa dùng** (trừ 652 tệp cũ), **0 rò rỉ fingerprint mảnh** giữa 3 tập mới: `ablation60` (`44 novel / 16 prior_overlap`, 56 cụm, max 2), `holdout4` (`109 / 41`, 115 cụm, max 20), `finals_reserve` (`101 / 37`, 107 cụm, max 5).
   - **Preflight Kaggle (`khiemvn/nest-p4-preflight-test`, Linux Python 3.13, 4 vCPU):** Fallback C1 sạch *trước* khi cài `spyrrow` (`valid=True, n_strict=10` trên `set_000000.json`), cài wheel offline `spyrrow 0.10.0`, probe động `preflight_cfg.json` (bọc `sparrow_engine.ladder()` ở `workers=2`; lưu ý khóa tiện ích `orient`/`sep` in ra trong `preflight_cfg.json` bị lệch chỉ số vị trí, còn `pos_args` thô `'free'`/`'mrr4'`/`'1.005'`, `effective_cfg_override` và `opts` xác nhận khớp 5/5 arm), `10/10` preflight `valid_pos`, full `pytest -m "not slow" --ignore=tests/test_pillar3_web.py`: **`184 passed, 1 skipped` (`test_legacy_solutions_still_valid` do không đóng gói 20 tệp B0 cũ), `16 slow deselected`, `0 failed`**.
   - **Exp A — Ablation 5 arm cùng lõi `sparrow` (`ablation60`, 60 ca mới, 300 lượt @ 100 s, cân bằng 12/12 mỗi ô `(arm, pos)` với 5 dịch vòng + 5 đảo ngược; `ΔWA = WA_cand − WA_base`, âm = giảm vải thừa):** **`300/300` `valid_pos`**, `0` TO, `0` fallback.
     - `A0_free` (Free-rotation Sparrow trong wrapper chung, `sep=1,005`): `1.049 bộ`, `WA = 123,57 m²` (`77,12%`)
     - `A1_mrr4`: **`1.087 bộ` (`+38` vs A0, `35W/0L/25T`, `p = 5,82×10⁻¹¹`, `ΔWA = −14,13 m² / −11,44%`, CI 95% tiết kiệm `D_i = WA_base − WA_cand`: `[+10,79, +17,51] m²`)**
     - `A2_wall_conc`: `1.087 bộ` (`+0` vs A1, `2W/2L/56T`, `p = 1,0`, `ΔWA = +0,21 m²` thêm vải thừa — trung tính trên 60 ca này)
     - `A3_no_slp`: `1.088 bộ` (`+1` vs A2, `3W/2L/55T`, `p = 1,0`, `ΔWA = −0,70 m²` giảm vải thừa)
     - `A4_head`: **`1.089 bộ` (`+1` vs A3, `+40` vs A0, `37W/0L/23T`, `p = 1,46×10⁻¹¹`, `ΔWA = −14,96 m² / −12,11%`, CI 95% tiết kiệm `D_i`: `[+11,49, +18,58] m²`)**; `5` lượt thử SLP, **`0/5` cứu thành công** (`+1` so với `A3` là nhiễu ngẫu nhiên `2W/1L/57T`, `p = 1,0`); `A4 vs A2` = `4W/2L/54T` (`p = 0,688`).
   - **Exp B — Xác nhận mù 1 lượt `holdout4` (150 ca mới, 115 cụm, 300 lượt @ 100 s, `A0_free` vs `A4_head`, cân bằng 75/75 vị trí):** **`300/300` `valid_pos`**, `0` TO (`wall_max = 99,50 s`, `p50 = 97,88 s`, `p95 = 99,26 s`, `p99 = 99,40 s`), `0` fallback, `0` geo trigger.
     - Toàn tập: **`2.629 → 2.717 (+88 bộ)`**, **`83W / 0L / 67T`** (`p = 2,068×10⁻²⁵`), **`WA: 305,36 → 273,19 m²` (`ΔWA = −32,17 m² / −10,536%`)**, 95% paired component-cluster bootstrap CI tiết kiệm `D_i`: **`[+22,58, +46,13] m²`**, `util: 77,38% → 79,76%` (`69,62%–85,86%`).
     - `novel` (109 ca, 94 cụm): **`+58 bộ, 56W/0L/53T` (`p = 2,776×10⁻¹⁷`), `ΔWA = −21,41 m² (−9,68%)`**, CI 95% tiết kiệm **`[+16,55, +26,88] m²`**.
     - `prior_overlap` (41 ca, 24 cụm): **`+30 bộ, 27W/0L/14T` (`p = 1,490×10⁻⁸`), `ΔWA = −10,76 m² (−12,79%)`**, CI 95% tiết kiệm **`[+4,56, +19,35] m²`**. *(Lưu ý: `94 + 24 = 118 ≠ 115` do `3` cụm hỗn hợp chứa cả tệp `novel` và `prior_overlap`: `c001` 14/6, `c048` 1/1, `c068` 1/1; `8` tệp `novel` này có 0 trùng fingerprint trực tiếp 1-hop với 652 tệp cũ, liên kết 2-hop qua tệp `prior_overlap`.)*
     - `Trans-SLP`: `18` lượt thử, cứu **`+4` ca** (`set_000261` `18→19`, `6001,25→5999,67 mm`; `set_000315` `16→17`, `6012,36→5999,93 mm`; `set_000534` `12→13`, `6003,28→5999,81 mm`; `set_000629` `13→14`, `6004,35→5999,84 mm`). Lũy kế toàn bộ **812 lượt chạy Kaggle 100 s** *(không phải 812 ca độc lập vì `E23a–d` lặp 5 nhánh trên cùng 60 ca `dev3`)*: **`+20` ca cứu nội bộ / `0` thua quan sát**.
     - **Kiểm chứng độc lập cục bộ:** `16/16` shard khớp SHA-256 commit `f2c0b93`; **`600/600` tệp output** tái kiểm định ở `competition_strict` cho **`0` sai lệch** (`99,9 s`).
   - **OOD 83 ca (9 họ, `nguyenminhtric/nest-p4-ood83-t30` @ 30 s, 4 vCPU):** **`83/83` hợp lệ strict, `0` timeout (`wall_max = 28,92 s`), `0` ca dưới `known_min_n`** (`78/78` khả thi `n ≥ known_min_n > 0`; `5/5` vô nghiệm `n = 0`). `geometric_solver` thắng `21/83` (`circle_r750_exact3`: `n=3` / `0,021 s`; `circle_r10_qty10`: `n=1.500` / `0,758 s`; `circle_r1_cap`: `n=15.000` / `0,723 s`).
   - **Exp C3 — Độ nhạy theo số worker `2 / 4 / 8` (cục bộ Windows i5-1135G7 4C/8T, 7,7 GB RAM, `legacy20`, 60 lượt @ 100 s, xen kẽ theo chu kỳ 6 hoán vị `[2, 4, 8]` — `20 = 3×6 + 2`, vị trí đầu `8/6/6`, [workers_local_report.json](../results/p4_summary/workers_local_report.json)):** `60/60` hợp lệ strict, `0` invalid, `0` timeout (`wall_max = 101,67 s`; `9/60` vượt nhẹ `100 s` mềm, `0/60` vượt `120 s` cứng).
     - `w = 2`: `19 valid_pos / 1 valid_zero`, `358 bộ`, `WA = 48,17 m²` (`73,24%`), `rss_max = 453,4 MB` (1 ca `set_000850.json` bị `mp.spawn` `start_timeout` trên Windows RAM thấp, fallback `C1` tìm `n = 11` rồi fail-closed về `n = 0` do `vcheck_out_timeout` — ngay trước/sau đó `w = 4` và `w = 8` đều đạt `13/16`; `0/600` ca gặp lỗi này trên Kaggle Linux 31 GB RAM).
     - **`w = 4` (đúng số nhân vật lý):** **`20/20 valid_pos`, `373 bộ`, `WA = 40,17 m²` (`77,68%`), `rss_max = 296,8 MB`, `wall_max = 101,28 s`** — cao nhất (`w4 vs w2`: `+15 bộ, 3W/0L/17T`, gồm ca `0` vs `13` và 2 ca thắng thực `+1` ở `set_000550`, `set_000950`).
     - `w = 8` (8 luồng HT trên 4 nhân vật lý): `20/20 valid_pos`, `371 bộ`, `WA = 40,66 m²` (`77,41%`), `rss_max = 250,9 MB`, `wall_max = 99,92 s` (`w8 vs w4`: `−2 bộ, 0W/2L/18T`, nghẽn HT nhẹ).
