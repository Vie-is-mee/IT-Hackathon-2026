# Giác sơ đồ cắt vải: IT Hackathon 2026 (vòng loại)

Đây là solver cho bài toán xếp rập 2D (irregular nesting): xếp nhiều bộ rập hoàn chỉnh nhất lên tấm vải 6000 × 1500 mm. Mảnh được xoay tự do nhưng không được lật, và hai mảnh phải cách nhau ít nhất 1 mm. Repo có kèm checker hình học vector và một web demo để xem sơ đồ cắt.

## Cài đặt

Cần Python 3.10 trở lên.

```bash
pip install -r requirements.txt
```

Dữ liệu huấn luyện của ban tổ chức:

```bash
git clone https://github.com/miqua2308/ITHackathon.git ../data/ITHackathon
```

## Chạy

| Mục đích | Lệnh |
|---|---|
| Giải một bộ test | `python solver.py input.json output.json --time 100 -v` |
| Kiểm tra lời giải | `python checker.py input.json output.json` |
| Vẽ SVG | `python render.py input.json output.json out.svg` |
| Chạy hàng loạt | `python run_batch.py --step 50 --time 60 --out results/batch.csv` |
| Web demo | `python web/server.py`, sau đó mở http://localhost:8000 |

`--time` là ngân sách thời gian tính bằng giây. Mặc định là 100 giây, chừa biên an toàn so với giới hạn 120 giây của đề. Theo mặc định solver dùng một nửa số nhân CPU, tối đa 12; muốn đổi thì dùng `--workers`.

## Thuật toán

1. **Tiền xử lý.** Với mỗi loại mảnh, solver thử 8 góc xoay: 0°, 90°, 180°, 270° và 4 góc làm hình chữ nhật bao nhỏ nhất. Mỗi góc được raster thành mặt nạ trên lưới 3–4 mm.
2. **Raster bảo thủ.** Mảnh được nới thêm `g/2 + 0,02 + ô·√2/2` trước khi đánh dấu ô. Hai mặt nạ không chồng nhau thì hai mảnh thật chắc chắn cách nhau hơn 1 mm. Vì vậy mọi vị trí tìm trên lưới đều hợp lệ về hình học.
3. **Bottom-Left Fill có điểm tiếp xúc.** Vị trí khả thi được tìm bằng tương quan FFT. Phổ của mặt nạ được lưu sẵn, cửa sổ tìm kiếm cố định ở sát "mặt trước" đang xếp. Điểm của mỗi vị trí bằng mép phải trừ β × độ dài tiếp xúc với mảnh khác hoặc mép vải, nên mảnh được ưu tiên ôm sát nhau.
4. **Không có bộ dở dang.** Nếu một mảnh không còn chỗ, cả bộ chứa nó bị gỡ ra.
5. **Nén chính xác ngay khi đặt** (`Packer.run_inc`, mặc định từ 14/12). Lưới chỉ dùng để chọn chỗ; mảnh vừa đặt được trượt trái → xuống → trái bằng khoảng cách chính xác (Shapely) tới khi khe còn 1,02 mm, rồi được đóng dấu lại lên lưới bằng **hình thật** đã trượt. Nhờ vậy mảnh sau thấy chỗ trống thật thay vì khoảng hở ~6,7 mm do raster bảo thủ. (Căn cứ: bước Construct + Compact của Umetani & Murakami 2022; đo: raster res 4 làm mảnh phình 9–14% diện tích trong pha tìm kiếm.)
6. **Đa khởi tạo song song.** Nhiều tiến trình chạy với thứ tự mảnh, trọng số β và độ phân giải ngẫu nhiên.
7. **Ruin & recreate phần đuôi** (mặc định từ 14/12). Sau pha greedy, mỗi tiến trình lặp lại: gỡ 1–3 bộ có mép phải lớn nhất, xếp lại bằng bước 5 với thứ tự và β ngẫu nhiên, nhận nếu được thêm bộ hoặc cùng số bộ mà ngắn hơn (nguyên lý ruin & recreate, Schrimpf et al. 2000).
8. **Nén vector + nhồi thêm bộ** ([compact.py](compact.py)) — đường cũ, chỉ dùng khi tắt bước 5 (`--override '{"inc": false, "rr": false}'` tái lập bản trước).
9. **Xuất kết quả.** Tọa độ được tính lại từ đỉnh gốc bằng phép xoay và dời, in 9 chữ số thập phân. Thứ tự đỉnh giữ nguyên như đầu vào.

Kết quả kiểm chứng (Kaggle CPU 4 vCPU, `--time 100`, ghép cặp cùng máy): dev60 947 → 971 bộ; holdout150 (tập giữ riêng, chạy một lần) 2.511 → **2.585** bộ (+74; 70 ca tăng, 0 ca giảm); mọi lời giải hợp lệ, wall tối đa 98 s. Chi tiết: [docs/05_DECISION_LOG.md](docs/05_DECISION_LOG.md).

## Cấu trúc

```
solver.py      xếp bằng lưới + FFT, đa khởi tạo song song
compact.py     nén vector chính xác và nhồi thêm bộ
checker.py     checker mô phỏng quy tắc chấm của đề (khe 1 mm, trong vải, đủ bộ, phép xoay cứng)
render.py      xuất SVG
run_batch.py   đánh giá hàng loạt, ghi CSV
web/           web demo (server Python chuẩn + HTML/JS)
results/       kết quả đánh giá
```

## Kê khai sử dụng AI

Xem [AI_DISCLOSURE.md](AI_DISCLOSURE.md).
