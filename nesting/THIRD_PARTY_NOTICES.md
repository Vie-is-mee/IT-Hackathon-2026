# Thông báo Giấy phép & Thành phần Bên thứ ba (`THIRD_PARTY_NOTICES`)

Tài liệu này kiểm kê đầy đủ các thư viện Python và thành phần nhị phân/native bên thứ ba được sử dụng trong sản phẩm **Tấc** (IT Hackathon 2026 — Vòng loại), đối chiếu trực tiếp từ metadata gói cài đặt (`importlib.metadata`) và SBOM CycloneDX của bánh xe (`spyrrow-0.10.0.dist-info/sboms/spyrrow.cyclonedx.json`).

**Tuyên bố nguyên trạng:** Nhóm Tấc **không chỉnh sửa** mã nguồn của bất kỳ thư viện bên thứ ba nào dưới đây (bao gồm các tệp MPL-2.0 và LGPL-2.1). Toàn bộ mã nguồn tự viết của nhóm là các tệp Python độc lập gọi thư viện qua giao diện công khai.

---

## 1. Bảng kiểm kê thành phần trực tiếp & thành phần đóng gói kèm

| Thành phần | Phiên bản kiểm chứng | Giấy phép | Nguồn upstream | Trạng thái sửa đổi | Vai trò trong sản phẩm |
|---|---:|---|---|---|---|
| **NumPy** | `2.4.6` (`>= 1.26`) | **BSD-3-Clause** *(kèm thành phần 0BSD/MIT/Zlib/CC0-1.0 trong wheel)* | https://github.com/numpy/numpy | Nguyên trạng | Tính toán mảng số học, đường dự phòng `C1`, tiền xử lý & validator |
| **SciPy** | `1.17.1` (`>= 1.11`) | **BSD-3-Clause** *(wheel liên kết động OpenBLAS BSD-3-Clause, LAPACK BSD-3-Clause-Open-MPI và GCC runtime `libgfortran` GPL-3.0-or-later WITH GCC-exception-3.1)* | https://github.com/scipy/scipy | Nguyên trạng | FFT & phép giãn nhị phân cho `C1`; giao diện `scipy.optimize.linprog` cho `slp_rescue.py` |
| **HiGHS** *(đóng gói trong SciPy)* | `1.12.0` *(kèm SciPy 1.17.1)* | **MIT** | https://github.com/ERGO-Code/HiGHS | Nguyên trạng | Bộ giải quy hoạch tuyến tính thưa (`method="highs"`) cho tầng nén hậu xử lý `Trans-SLP` (`slp_rescue.py`) |
| **Shapely** | `2.2.0` (`>= 2.0`) | **BSD-3-Clause** | https://github.com/shapely/shapely | Nguyên trạng | Bao gói Python cho hình học vector 2D trong `validator.py`, `compact.py`, `sparrow_engine.py`, `slp_rescue.py` |
| **GEOS** *(liên kết động trong wheel Shapely)* | `3.14.1` | **LGPL-2.1-or-later** | https://libgeos.org/ | Nguyên trạng | Động cơ hình học C/C++ (STRtree, khoảng cách Euclid chính xác, đa giác) được Shapely gọi ở runtime |
| **spyrrow** | `0.10.0` *(tùy chọn; thiếu tự fallback `C1`)* | **MIT** | https://github.com/PaulDL-RS/spyrrow | Nguyên trạng | Wrapper Python (PyO3 `0.29.3`, MIT OR Apache-2.0) gọi thuật toán strip packing `sparrow` |
| **sparrow** *(đóng gói trong `spyrrow 0.10.0`)* | `0.3.0` (`rev b8ef0331`) | **MIT** | https://github.com/JeroenGar/sparrow | Nguyên trạng | Thuật toán tối ưu strip packing 2D (Gardeyn, Vanden Berghe, Wauters 2025, arXiv:2509.13329) |
| **jagua-rs** *(đóng gói trong `spyrrow 0.10.0`)* | `2.0.0` | **MPL-2.0** | https://crates.io/crates/jagua-rs | Nguyên trạng | Động cơ phát hiện va chạm 2D bất quy tắc bằng Rust (arXiv:2508.08341) |

*(Công cụ kiểm thử phát triển, không bắt buộc khi chạy solver: `pytest`, MIT — https://github.com/pytest-dev/pytest.)*

---

## 2. Ghi chú tuân thủ giấy phép copyleft yếu (`MPL-2.0` và `LGPL-2.1`)

1. **`jagua-rs 2.0.0` (Mozilla Public License 2.0 — copyleft cấp tệp):**
   - Nhóm sử dụng `jagua-rs` nguyên trạng thông qua gói phát hành chính thức `spyrrow==0.10.0` trên PyPI, không sửa đổi bất kỳ tệp mã nguồn nào của `jagua-rs`.
   - Các tệp Python độc lập do nhóm Tấc viết (`solver.py`, `sparrow_engine.py`, `slp_rescue.py`, `validator.py`, `compact.py`, `web/*`) chỉ tương tác qua API công khai của `spyrrow` và không bị bắt buộc chuyển sang MPL-2.0.
   - Khi phân phối kèm wheel nhị phân `spyrrow`, giữ nguyên thư mục `spyrrow-0.10.0.dist-info/` (gồm `licenses/LICENSE.txt` và `sboms/spyrrow.cyclonedx.json`) cùng liên kết lấy mã nguồn `jagua-rs 2.0.0` tại https://crates.io/crates/jagua-rs (và bản văn giấy phép MPL-2.0 tại https://www.mozilla.org/en-US/MPL/2.0/).
2. **`GEOS 3.14.1` (GNU Lesser General Public License 2.1 — copyleft thư viện):**
   - Tách bạch rõ ràng với giấy phép **BSD-3-Clause** của **Shapely** (khắc phục việc gộp nhầm trước đây).
   - `GEOS` được liên kết động nguyên trạng trong wheel chính thức của `Shapely`; người dùng/BTC có thể cài đặt độc lập qua `pip` hoặc thay thế thư viện chia sẻ GEOS theo đúng điều khoản LGPL-2.1 (https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html).

---

## 3. Cài đặt không phụ thuộc wheel native `spyrrow`

Nếu môi trường chấm không hỗ trợ wheel Rust `spyrrow==0.10.0` hoặc chạy hoàn toàn offline không có bánh xe `spyrrow`, cài riêng `requirements-base.txt`:

```bash
pip install -r requirements-base.txt
python scripts/smoke_check.py --force-c1
```

Solver sẽ phát hiện thiếu `spyrrow` trong `< 1 ms` và tự động chạy bằng đường dự phòng thuần Python **`C1`** (`NumPy + SciPy + Shapely`).
