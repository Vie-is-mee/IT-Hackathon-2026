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

### 2026-12-14 · E00 · Tái lập B0 trên laptop (legacy20, --time 60, 4 worker)
- Run: `results/runs/E00_B0_t60_w4/` — (điền sau khi chạy xong)
