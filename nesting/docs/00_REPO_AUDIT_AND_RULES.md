# 00 — Audit repo và đối chiếu luật (Stage 0)

Cập nhật: 14/12/2026. Nhãn bằng chứng: **[XÁC NHẬN]** đã chạy/đọc trực tiếp; **[GIẢ THUYẾT]** suy luận chưa tái hiện; **[CHƯA KIỂM]**.

## 1. Nguồn và snapshot

| Mục | Giá trị |
|---|---|
| Repo GitHub `kaitokid9569/IT-Hackathon-2026---H-Qu-c-t-` | private; tài khoản gh đang dùng trên máy không truy cập được → làm việc trên ZIP |
| ZIP snapshot | `IT-Hackathon-2026---H-Qu-c-t--main.zip`, sha256 `41ee508dad7f26a1f3e24fc625a83014775fa240e9437754c90ad028924db806`, file mới nhất trong ZIP: 08/12/2026 02:29 |
| Git cục bộ | `repo/` khởi tạo từ ZIP; commit `B0` (tag `B0`) = nguyên trạng; nhánh làm việc `dev/p0`. **Chưa push, không có SHA GitHub.** |
| Đề / thể lệ | sha256 đề `511ef0f3…0645e0` (giống bản trong ZIP), thể lệ `aa27df71…cc1697` (giống bản trong ZIP) |
| Trang BTC | `https://it-hackathon-2026.vercel.app/` — bundle `assets/index-DDIBCydP.js` sha256 `db342bf2…58593`, tải 14/12/2026 (lưu ở `official_site/` ngoài repo) |
| Môi trường đo | i5-1135G7 (4 nhân/8 luồng), RAM 7,7 GB (trống ~0,9 GB lúc đo), Windows 11, Python 3.11.8, NumPy 2.4.6, SciPy 1.17.1, Shapely 2.2.0 / GEOS 3.14.1 |

Máy của baseline (theo hồ sơ): 16 CPU / 24 GB. Mặc định `workers = min(12, cpu//2)` nên trên laptop này là 4 worker, trên máy hồ sơ là 8. **Số liệu runtime/n giữa hai máy không so trực tiếp được.**

## 2. Inventory mã B0

| File | Vai trò | Ghi chú audit |
|---|---|---|
| `solver.py` (371 dòng) | `Orientation` (xoay, raster mask + ring), `candidate_angles` (0/90/180/270 + 4 góc MRR, `n_extra` có nhưng `random_config` luôn đặt 0), `Packer` (lưới bảo thủ, FFT correlation theo cửa sổ `back`=800 mm rồi full scan, điểm = mép phải − β·tiếp xúc), `run` (xếp theo nhóm bộ, gỡ bộ hỏng), `worker` (đa khởi tạo 40% thời gian rồi `compact.improve`), `solve` (spawn Pool, `pool.map`), `dump` | [XÁC NHẬN] đúng như mô tả master prompt |
| `compact.py` (184) | `Layout` vector; `compact` trượt x−/y− bằng bước nhân đôi/chia đôi, kiểm khoảng cách tại điểm cuối (MIN_D = 1,02); `raster` raster hóa lại; `improve` thử thêm 1 bộ với β∈{1, .5, 1.5} | [XÁC NHẬN] không có xoay liên tục, không destroy/repair |
| `checker.py` (137) | khớp rigid bằng số phức, biên, đủ bộ, STRtree + distance | [XÁC NHẬN] lỗi bỏ sót hình tròn (mục 4.1) |
| `run_batch.py` | chạy `solve` trong cùng tiến trình, đo thời gian solve (không gồm khởi động), ghi CSV | không có hard timeout, manifest, seed log |
| `exp.py` | thử 1 cấu hình `Packer.run(deadline=None)` | chỉ thăm dò |
| `web/server.py`, `web/static/*`, `render.py` | demo HTTP local + SVG | [XÁC NHẬN] `app.js` `drawSheet/drawPieces` nhúng `set_id`, `L/W`, `center`, `quantity`, tọa độ đỉnh từ JSON tải lên vào `innerHTML` không escape → XSS nếu nạp file độc hại; `index.html` tải Google Fonts (cần mạng). Rủi ro thấp (demo local) — sửa ở P3 trước khi demo công khai |
| `results/batch.csv`, `results/solutions/` | 20 test (mỗi file thứ 50) | xem mục 5 |

Luồng gọi (B0): `main → solve → Pool.map(worker) → [Packer(...) → Orientation × góc] → Packer.run → find → _eval_window (rfft2/irfft2)` ; sau greedy: `compact.improve → Layout.compact → (Layout.raster → Packer.run(1, grid)) lặp` ; `solve` chọn max (n, −length) → `dump`.

## 3. Đối chiếu luật (đề + thể lệ, đọc trực tiếp)

| Quy tắc (đề) | B0 xử lý | Trạng thái |
|---|---|---|
| L=6000, W=1500, khe g=1 mm giữa mọi cặp (kể cả cùng bộ), không khe với mép vải | GAP=1, mép vải chạm được | đúng |
| Xoay tự do, không lật, không scale; đỉnh nộp cùng số lượng/thứ tự | đỉnh xuất được tính lại từ đỉnh gốc bằng phép xoay + dời | đúng |
| Hình tròn: chỉ nộp tâm, r nguyên ≥ 1 | hỗ trợ, nhưng raster tròn thiếu an toàn (4.2) | **đã sửa ở P0** |
| ε = 1e-6 mm; khuyến nghị in ≥ 9 chữ số thập phân | `float(f"{x:.9f}")` | đúng; P0 thêm kiểm lại file sau khi ghi |
| Bộ phải đủ loại × quantity; n = số set_id khác nhau | gỡ bộ hỏng | đúng |
| Không truy cập mạng; không nhận diện test để trả bố cục dựng sẵn | không có | đúng |
| ≤ 2 phút mỗi bộ; cách đo thời gian "sẽ công bố sau" | `--time 100` tính từ lúc gọi `solve` + có thể cộng 15 s + `pool.map` chờ hết | **thiếu cận trên cứng → đã sửa ở P0** |
| Chấm: WA nhỏ nhất; WA chênh < 0,01 mm² coi bằng → so thời gian | — | dùng tổng WA strict làm thước đo chính |

### Điểm mơ hồ cần hỏi BTC (chưa tự suy luật)
1. **Một vi phạm thì sao?** Đề có 3 câu khác nhau: (a) "số bộ cuối cùng … sau khi đã trừ các bộ bị vi phạm", (b) "chỉ một vi phạm khe là lời giải bị tính n = 0", (c) "Bộ test không hợp lệ … có WA = L × W". Ta lưu cả điểm raw (a) và strict (b,c); **quyết định dùng strict**.
2. **Cách đo thời gian chạy** (wall-clock gồm khởi động Python? số CPU máy chấm?). Ta đo end-to-end và giữ mặc định 100 s.
3. **Bộ test chấm chỉ dùng ở chung kết**: đề ghi "Sẽ sử dụng bộ test để chấm điểm sau khi vào vòng chung kết"; vòng loại 21/12 BGK "chấm ý tưởng sơ bộ" (thể lệ Điều 8). Cách cộng điểm rubric 100 đ (Điều 15) với tổng WA chưa rõ.
4. **Kế thừa mã ở chung kết**: Điều 9 khoản 1 "mọi dòng mã … viết trong 24+ giờ" nhưng cũng "bắt buộc kế thừa vòng loại"; khoản 2 cho dùng mã có sẵn "nếu đã công khai trước ngày khai mạc và khai báo đầy đủ" và phần đó không tính điểm sáng tạo/kỹ thuật. Repo hiện **private** → nếu muốn dùng lại ở chung kết cần (i) hỏi BTC, (ii) đội tự quyết công khai trước 26/12. Không tự công khai.
5. **Checker chính thức**: trang BTC chỉ có công cụ tương tác; xem mục 6.
6. Trường thừa trong placement (vd. vừa `vertices` vừa `center`) và `set_id` âm có bị từ chối không. Validator của ta coi `set_id` âm/không nguyên là lỗi (giống trang BTC), trường thừa được bỏ qua.

## 4. Phát hiện P0

### 4.1 Checker B0 bỏ sót va chạm có hình tròn — [XÁC NHẬN]
`checker.py:98–115` (B0): STRtree trên `Point` cho hình tròn; truy vấn polygon chỉ nới `g`, truy vấn tròn nới `r+g+1` của chính nó, không tính bán kính phía kia; thêm `if j <= i: continue` nên kết quả phụ thuộc thứ tự.
- Fixture A (P vuông 10, C r=5 tâm (14,5), chồng 1 mm): B0 `valid=True` khi P đứng trước, `False` khi đảo thứ tự.
- Fixture B (A r=5 tâm (15,20), B r=10 tâm (29,20), tâm cách 14 < 15): B0 `valid=True` cả hai thứ tự.
- Sửa: `validator.py` — broad-phase AABB thật (tròn = tâm ± r) nới g, truy vấn đối xứng; narrow-phase chính xác. Test: `tests/test_validator.py` (fixture A/B, ngưỡng ±ε, chứa nhau, sát mép, 25 layout ngẫu nhiên so brute force O(M²) + hoán vị). `checker.check_b0` giữ lại chỉ để test ghi nhận hành vi lỗi.

### 4.2 Raster thiếu phủ với hình tròn — [XÁC NHẬN thiếu phủ; GIẢ THUYẾT về lời giải lỗi]
Điều kiện đủ của lập luận raster: mặt nạ phải chứa **mọi tâm ô cách hình thật ≤ g/2 + h√2/2**. GEOS `buffer` đặt đỉnh trên cung, dây cung nằm trong → thiếu tối đa sagitta = R(1 − cos(π/4q)).
- `Orientation` tròn (q=32): thiếu ô khi r ≥ 200 (res 3) / r = 749 (res 4), sâu tới 0,19 mm > SAFETY 0,02.
- `Layout.raster` tròn (q=8): thiếu ô từ r = 10 (res 3), r = 200 thiếu sâu ~0,96 mm.
- Polygon (q=8, rb ≈ 3,35 mm ở res 4): sagitta 0,016 < 0,02 → đạt (test trên 3 file thật × góc).
- Sửa: hình tròn dùng mặt nạ khoảng cách chính xác; polygon chọn q theo cận sagitta ≤ 0,9·SAFETY (`safe_quad_segs`, vẫn ra q = 8 ở res 2–4 nên hành vi trên dữ liệu thật không đổi). Test `tests/test_raster_safety.py`: B0 fail 9 ca, bản sửa pass.
- Chưa dựng được lời giải B0 thực sự sai do lỗi này (dữ liệu train không có hình tròn). Dù vậy validator cuối giờ chặn mọi ứng viên lỗi (4.3).

### 4.3 Không có kiểm tra cuối, không có cận trên thời gian cứng — [XÁC NHẬN qua đọc mã]
- `Packer.run` trả `None` khi hết giờ → vứt cả các bộ đã hoàn chỉnh; lượt đầu của worker dùng `deadline + 15`; `pool.map` chờ mọi worker; `solve`/CLI không kiểm lời giải trước khi ghi.
- Sửa (P0): `Packer.run` trả các bộ hoàn chỉnh khi hết giờ; bỏ `+15`; mỗi worker là `Process` gửi checkpoint (sau greedy) và kết quả cuối qua `Queue`; coordinator dừng cứng ở `T_ENTRY + time − reserve(2 s)`, terminate worker còn sống; `select_valid` chỉ nhận ứng viên qua validator, nếu không có thì gỡ bộ vi phạm và kiểm lại, cuối cùng là bố cục rỗng; `dump` ghi file tạm, đọc lại bằng JSON chặt, kiểm, rồi `os.replace`.
- `--time` nay là ngân sách **end-to-end** tính từ lúc tiến trình khởi động (trước khi nạp numpy).

### 4.4 Biên tài nguyên — [XÁC NHẬN một phần]
- `run` dựng list U × qty mục: với mảnh rất nhỏ (vd. tròn r=1, 40 mảnh/bộ ⇒ U ≈ 71 nghìn) list cỡ 2,8 triệu. Sửa: sinh lười theo nhóm, thứ tự giống hệt B0.
- Mảnh rất nhỏ/ rất nhiều: raster 3–4 mm không xếp hiệu quả → P2 (fast path lưới đều cho tròn/chữ nhật, có kiểm validator).
- Chưa đo: mask cho mảnh 256 đỉnh, offset tọa độ cực lớn trong solver (validator đã test), oversubscription luồng FFT khi `workers=1` (`FFT_WORKERS=-1`).

## 5. Số liệu baseline
- `results/batch.csv` (máy hồ sơ, 60 s): tổng n = 337, tổng WA = 53.583.199,58 mm² (CSV làm tròn từng dòng → 53.583.199,60). [XÁC NHẬN] 20/20 lời giải đã lưu hợp lệ trước validator mới.
- Tái lập trên laptop: xem `05_DECISION_LOG.md` (E00).
- Thống kê 1000 file train [XÁC NHẬN]: 1000/1000 hợp lệ, L×W luôn 6000×1500, 0 hình tròn, 6–16 loại (trung vị 12), 9–40 mảnh/bộ (trung vị 25; đề ghi 8–40), 4–96 đỉnh (trung vị 36), cận trên 6–44 (trung vị 21), U × mảnh 180–1428.
- Số liệu "BLF toàn cục 10 bộ → theo bộ 25 → nén 26" trong `thuyet-minh.md`: do nhóm báo cáo, **chưa tái lập**.

## 6. Công cụ trên trang BTC — [XÁC NHẬN qua đọc bundle JS]
- Trang là trình xếp tương tác (React) có checker riêng: khe dùng số học BigInt khi tọa độ nguyên, số thực khi không; tròn–tròn `|c1−c2| + 1e-10 ≥ r1 + r2 + (g − 1e-6)`; tròn–đa giác `dist(tâm, polygon) + 1e-10 ≥ r + (g − 1e-6)`, tâm trong đa giác ⇒ khoảng cách 0. Ngữ nghĩa khớp đề và validator của ta.
- **Nút "Import layout" chỉ nhận đa giác xoay đúng 0/90/180/270°** (khớp đỉnh sai số 1e-5) hoặc placement có thêm trường `rotation, x, y`; giới hạn 400 mảnh. File đầu ra đúng đề với góc tự do (như của ta) sẽ bị báo "Invalid layout file" trên trang này. Đây **không phải** checker chấm điểm; chỉ dùng để minh họa. Ghi thành câu hỏi BTC: checker chính thức (JSON đỉnh, khớp rigid số phức như đề mô tả) có được công bố không.

## 7. Ma trận rủi ro

| Rủi ro | Mức | Trạng thái |
|---|---|---|
| Lời giải có hình tròn vi phạm khe (raster thiếu phủ, checker bỏ sót) ⇒ strict n = 0 | Cao | Đã sửa + validator cuối |
| Quá 120 s (không cận cứng, +15 s, `pool.map`) ⇒ WA = L×W | Cao | Đã sửa; cần đo p95/max trên máy chấm |
| Hết giờ trong lượt greedy đầu ⇒ mất mọi bộ | Trung bình | Đã sửa (anytime) |
| Thiếu RAM (4 worker ~0,5–0,8 GB tổng trên laptop; máy chấm không rõ) | Trung bình | Đo RSS mỗi run |
| Input lạ (mảnh rất nhỏ, rất nhiều, 256 đỉnh, tròn lớn) chậm/không xếp | Trung bình | Chặn bộ nhớ; tối ưu ở P2 |
| Đề chung kết thêm ràng buộc mới | Không rõ | Chỉ chuẩn bị điểm mở rộng, không làm trước |
| Dùng mã private ở chung kết trái Điều 9 | Cao (quy chế) | Hỏi BTC; đội quyết định công khai |

## 8. Lệnh tái lập
```bash
cd repo/nesting
python -m pytest -m "not slow"          # ~45 s: validator + raster safety + select/dump
python -m pytest                        # thêm test subprocess (deadline, crash, hang)
python validator.py ../data/ITHackathon/train/set_000000.json results/solutions/set_000000.json
python benchmarks/run_bench.py --run-id <id> --inputs legacy20 --time 60 --workers 4
```
