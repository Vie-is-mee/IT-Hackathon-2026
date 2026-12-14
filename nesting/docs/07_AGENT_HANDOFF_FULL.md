# 07 — HANDOFF ĐẦY ĐỦ CHO AGENT TIẾP THEO (đọc file này trước tiên)

> **Cập nhật lần cuối:** 15/12/2026 ~00:45 (GMT+7) · người viết: Claude Code (Opus 5.5) · nhánh `dev/p0`
> File này tự đủ ngữ cảnh. Các file khác: `05_DECISION_LOG.md` (nhật ký thí nghiệm chi tiết, nguồn sự thật về số liệu),
> `06_HANDOFF_AND_STATUS.md` (tóm tắt ngắn), `02_RESEARCH_MATRIX.md` (nguồn paper R1–R10), `03_EXPERIMENT_PROTOCOL.md`.
> Quy ước: agent nào làm tiếp thì **cập nhật mục 0, 6, 7, 8** của file này sau mỗi mốc (kết quả mới, job mới, quyết định mới).

---

## 0. Tóm tắt 30 giây (trạng thái hiện tại)

- **Bài toán:** xếp tối đa số **bộ rập hoàn chỉnh** lên tấm vải L×W = 6000×1500 mm, khe cắt ≥ 1 mm, xoay tự do (không lật),
  ≤ 120 s/bộ test. Điểm WA = L·W − n·A_set (nhỏ hơn tốt hơn; WA bằng nhau ⇒ chạy nhanh hơn thắng). Dùng điểm **strict**
  (1 lỗi bất kỳ ⇒ n = 0).
- **Bản mặc định đã kiểm (tag cục bộ `C1`, commit da121aa):** raster BLF + `inc` (nén chính xác mỗi lần đặt) + `rr`
  (ruin & recreate đuôi). Holdout150: 2.585 bộ vs 2.511 bản cũ (+74, 70 thắng / 0 thua).
- **Hướng mới đang kiểm (E15, commit 9818f2f):** engine **sparrow** (SOTA nesting mã nguồn mở, MIT) qua gói Python
  `spyrrow`, bật bằng `--override '{"engine": "sparrow"}'`. Cục bộ 6 ca dev2: **100 → 107 bộ** (+7%), mọi lời giải hợp lệ.
  **Chưa là mặc định** — chờ A/B Kaggle E15.
- **Phát hiện mới nhất (E16, cục bộ):** giới hạn góc xoay (ortho4 / mrr4 / mix8) cho sparrow chiều dài ngắn hơn xoay tự do
  1,4–5,5% ở mọi ca × seed. Engine giờ có `sp_orient` (mặc định **mrr4** = 4 góc vuông quanh hộp bao nhỏ nhất). Ca 923:
  33 bộ (C1: 30). Đang A/B trên Kaggle (E17).
- E14: `rr` chỉ +1 / 60 trên dev2 ⇒ phần tăng của C1 gần như từ `inc`.
- **Hạn:** nộp vòng loại **20/12/2026 23:59**. Mã được tag lúc hết giờ là bản chấm.

## 1. Vị trí, môi trường, quy tắc bắt buộc

- Thư mục gốc: `J:\vi\AI_Competition\IT Hackathon\`
  - `repo/` — git **cục bộ**, nhánh `dev/p0`; tag `B0` (gốc), `C1` (inc+rr mặc định). **Chưa push lên GitHub** —
    chỉ push khi user đồng ý. Commit **không** ghi tên Claude / Co-Authored-By.
  - `repo/nesting/` — toàn bộ mã solver; `repo/data/ITHackathon/train/set_000000..000999.json` — dữ liệu train (1000 file).
  - `wt_b0/` — worktree ở tag B0. `CLAUDE_CODE_MASTER_PROMPT_IT_HACKATHON_2026.md` — chỉ thị điều hành (stage gate).
  - `02 - Đề thi ...docx`, `03 - Thể lệ ...docx` — đề + thể lệ gốc.
- Máy: Windows 11, i5-1135G7 4C/8T, RAM 7,7 GB. Python `I:\Python` 3.11.8. **PYTHONPATH mặc định = `I:\Python_Libraries`**
  (đừng ghi đè; nối thêm: `PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH"`). Mọi thứ cài/tải đặt ở ổ **I:**.
  - spyrrow 0.10.0 cài tại `I:/pylibs/spyrrow` (pip --target); wheel Linux cp310–313 ở `I:/pylibs/wheels`.
- Quy tắc từ chỉ thị + user:
  - Không push / public repo / xóa file / force-push / sửa form đăng ký; không gửi dữ liệu mật / PII ra ngoài.
  - Hỏi trước khi chạy > 1 giờ trên tài nguyên trả phí. Kaggle CPU miễn phí thì user đã cho phép.
  - Không tuyên bố kết quả chưa đo. Báo cả kết quả âm.
  - Không nhận dạng test / tra layout dựng sẵn.
  - Trả lời user bằng **tiếng Việt**.
- **Thể lệ (Điều 9):** được dùng thư viện / mã nguồn mở có giấy phép phù hợp, **phải khai báo**.
  - sparrow MIT, spyrrow MIT, jagua-rs MPL-2.0 (dùng nguyên dạng).
  - Nhớ cập nhật `AI_DISCLOSURE.md` + README nếu bật engine sparrow.
  - Giám khảo vòng sau có tiêu chí "phần việc tự làm": phần quy đổi knapsack → strip, leo thang n, validator, chọn góc
    là đóng góp của đội. Nêu rõ khi thuyết trình.

## 2. Kaggle (chạy benchmark CPU)

- Credentials: `J:/.kaggle/account_*` (KHÔNG phải I:).
  - Đang dùng cho dự án này: `account_khiem` = **khiemvn**, `account_triet_2` = **nguyenminhtric**.
  - **CẤM** `account_vi` = barakuga.
  - nguyenminhtric có dataset / notebook riêng của user: không đụng cái cũ, chỉ tạo mới (private).
  - Trên khiemvn và nguyenminhtric có kernel CS331 (`cs331-v2-*`) của phiên khác: **không đụng**. Lúc 00:00 15/12, e168 và
    e169 trên khiemvn đã QUEUED hơn 2 giờ; phiên CS331 tự lo.
- Dataset private:
  - `khiemvn/nest-train-data`, `nguyenminhtric/nest-train-data` (dữ liệu train);
  - `khiemvn/nest-wheels` (4 wheel spyrrow).
  - Dataset wheels **chỉ có trên khiemvn**; muốn chạy sparrow trên tài khoản khác phải tạo dataset wheel ở đó
    (upload từ máy nhà: `cd I:/pylibs/wheels && kaggle datasets create -p .`; sửa id trong `dataset-metadata.json`).
- Dựng notebook:
  ```bash
  cd repo/nesting
  python benchmarks/kaggle/build_kernel.py --owner khiemvn --slug <slug> --out <dir> [--wheels nest-wheels] \
     --cmd "python benchmarks/ab_interleave.py --split dev2 --slice 0:20 --time 100 --run-a <A> --run-b <B> --override-b '{\"engine\": \"sparrow\"}'"
  KAGGLE_CONFIG_DIR=J:/.kaggle/account_khiem kaggle kernels push -p <dir>
  ```
  - Notebook CPU, private, không internet; mã nhúng base64.
  - **Không nhúng wheel vào notebook**: notebook 5 MB bị lỗi 400, nên phải dùng dataset.
  - Cell cài spyrrow sẽ `import spyrrow` để fail sớm.
  - Kết quả nằm ở `results.tgz` (chứa `results/runs/<RUN>/records.jsonl`).
- Thu kết quả (tar trên Windows cần `--force-local` vì đường dẫn có `I:`):
  ```bash
  KAGGLE_CONFIG_DIR=J:/.kaggle/account_khiem kaggle kernels output khiemvn/<slug> -p <dir>
  ```
  Giải nén `results.tgz`, gộp `records.jsonl` các phần vào `repo/nesting/results/runs/<RUN>/`, rồi chạy
  `python benchmarks/compare_runs.py results/runs/<A> results/runs/<B>`.
- Luật an toàn:
  - 1 thí nghiệm = 1 tài khoản (nhiều kernel cùng tài khoản thì được);
  - poll trạng thái thưa (≥ 3–4 phút);
  - QUEUED > 5 phút ⇒ hủy rồi đẩy lại cùng tài khoản;
  - kiểm slot fail-closed (timeout = bận);
  - không tunnel / keep-alive.
- Script theo dõi: `I:/tmp/claude/s/266576807068/scratchpad/kg/watch3.sh acc:owner/slug ...` chỉ in khi trạng thái đổi.
  Thư mục scratchpad này có thể bị xóa; nếu mất thì viết lại vòng lặp `kaggle kernels status`.

## 3. Kiến trúc mã (`repo/nesting/`)

| File | Vai trò |
|---|---|
| `solver.py` | CLI `python solver.py in.json out.json --time 100 [-v] [--workers N] [--override JSON]`. `DEFAULT_CFG = {"inc": True, "rr": True}`. `solve()`: nếu `engine == "sparrow"` ⇒ `_solve_sparrow` (lỗi / thiếu thư viện ⇒ rơi về đường cũ). Đường cũ: đa tiến trình `worker()` = vòng greedy (`Packer.run_inc` / `run`) đến `greedy_frac·T` (0,4), rồi `ruin_recreate` (nếu rr) hoặc `improve`. `select_valid` kiểm validator; `dump` ghi JSON nguyên tử + kiểm lại. |
| `sparrow_engine.py` | E15. `ladder(inp, budget, start_frac=0.5, workers=4, sep=1.02, seed=0, log)`. Leo thang n từ 0,5·UB, bước thích nghi `max(n+1, ⌊n·L/w⌋)`. Mỗi n chạy 1 tiến trình con (spawn) gọi `spyrrow` với `allowed_orientations=None` (xoay tự do — **có thể đổi sang ortho4, xem E16**) và `min_items_separation=1.02`. Con gửi lời giải khả thi đầu tiên có chiều dài ≤ L; cha kiểm `validator.check` strict, giết con, sang n+1. `MAX_ITEMS = 3000` (vượt ⇒ trả None ⇒ đường cũ). Log `trace` và `wmin_fail` (chiều dài khả thi ngắn nhất của n thất bại). |
| `compact.py` | `Layout`, `improve` / `improve_layout` (nén vector + nhồi bộ), dùng khi tắt inc/rr. |
| `validator.py` | Oracle độc lập: strict / raw, AABB broad-phase + shapely distance, schema chặt. `check(inp, out)`, `validate_input`, `upper_bound`. |
| `checker.py` | Checker bản B0 (tham khảo). |
| `benchmarks/run_bench.py` | Chạy solver trên danh sách ca, ghi `results/runs/<id>/records.jsonl` (n_strict, WA, wall, RSS, valid). `--hard-timeout`. |
| `benchmarks/ab_interleave.py` | A/B ghép cặp từng ca, đảo AB/BA xen kẽ. `--override-a/b` JSON. |
| `benchmarks/compare_runs.py` | Tổng n / WA, thắng / thua, sign test, wall max, timeout. |
| `benchmarks/splits.json` | `legacy20`, `dev60`, `holdout150` (**đã dùng 1 lần ở E13**), `dev2` (60), `holdout2` (152, **chưa dùng — dành xác nhận cuối**). |
| `experiments/` | Prototype: `omp_proto.py` (E04), `nfp_blf.py` (E06), `inc_compact.py` (E07–E11), `sparrow_proto.py`, `sparrow_ladder.py` (CLI cho engine), `sparrow_params.py` (E16: so biến thể cấu hình sparrow bằng chiều dài strip với n cố định). |
| `tests/test_solver_p0.py` | pytest (128 test + 2 test sparrow; test sparrow skip nếu thiếu spyrrow). Chạy: `PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python -m pytest -q` (~150 s). |

Dữ liệu train (đo 15/12):
- UB = ⌊LW / A_set⌋ từ 6 đến 44 (trung vị 21);
- 9–40 mảnh mỗi bộ;
- tối đa 1.428 mảnh ở UB;
- **không có hình tròn** (code vẫn hỗ trợ tròn);
- 56% mảnh có hộp bao theo trục lệch ≤ 1% so với hộp bao xoay nhỏ nhất, tức phần lớn mảnh đã nằm theo trục.

## 4. Lịch sử thí nghiệm (tóm tắt; chi tiết + số liệu ở `05_DECISION_LOG.md`)

| Mã | Nội dung | Kết quả | Quyết định |
|---|---|---|---|
| P0 | sửa lỗi hợp lệ, timeout, validator | — | nền B0-fixed |
| A04 | đo khe / mật độ | khe láng giềng trung vị 1,02 mm; mật độ 0,67–0,77; raster res 4 làm mảnh phình 9–14% | xác định nút thắt: raster bảo thủ + tìm kiếm nông |
| E04 | OMP + GLS trên raster | 331 vs 335 | loại |
| E05 | res 2 | +3 / 343 @240 s, p = 0,375 | loại |
| E06 | NFP bằng Python | 0,45 s / NFP, quá chậm | loại |
| E07 / E08 | `inc` nén chính xác khi đặt | dev60 947 → 969 (22 / 0) | **giữ** |
| E09 | greedy_frac 1,0 | +1, p = 1 | loại |
| E10 | raster "tight" | n giảm | loại |
| E11 / E12 | `rr` ruin & recreate | dev60 +2 (3 / 1) | giữ (gộp vào C1) |
| E13 | holdout150: B0-fixed vs inc+rr | **2.511 → 2.585 (+74, 70 / 0)**, 150 / 150 hợp lệ | **C1 = mặc định** |
| Chẩn đoán | worker inc+rr | mỗi worker chỉ **1–2 lượt greedy / 40 s**, R&R 2–9 lần thử | tìm kiếm quá nông ⇒ cần bộ máy va chạm nhanh |
| E15-proto | sparrow leo thang n (cục bộ, 6 ca dev2, 95 s) | 6→7, 16→17, 9→10, 13→14, 26→28, 30→31 (100 → 107), strict hợp lệ; n+1 thất bại còn dài hơn L 1,5–5,9% | đưa vào engine tùy chọn; chờ A/B |
| E14 | dev2: inc vs inc+rr (Kaggle) | 1.018 → 1.019 (1 / 0) | rr đóng góp nhỏ |
| E16 | biến thể góc sparrow (n = n_đạt + 1, 40 s, đo chiều dài, 4 ca × 2 seed) | giới hạn góc thắng free mọi ca (−1,4…−5,5%); mrr4 ≈ ortho4 ≈ mix8 (khác biệt trong nhiễu) | `sp_orient` mặc định mrr4; A/B ở E17 |

Bài học rút ra:
1. Đo chẩn đoán trước khi tinh chỉnh. Chẩn đoán "1–2 lượt greedy" mới cho thấy tinh chỉnh tham số là đường cụt.
2. Một bộ máy đã kiểm chứng (sparrow) hơn hẳn việc tự viết lại thuật toán bằng Python.
3. Thước đo liên tục (chiều dài với n cố định) ít nhiễu hơn n, nên dùng nó để chọn cấu hình rồi mới A/B bằng n.
4. Mọi lựa chọn chỉnh trên dev2 phải xác nhận trên `holdout2` (chưa dùng) để tránh overfit.

## 5. Các phép đo / lệnh quan trọng

```bash
cd "J:/vi/AI_Competition/IT Hackathon/repo/nesting"
# chạy engine sparrow 1 ca (in trace leo thang)
PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python experiments/sparrow_ladder.py set_000266.json --time 95
# so biến thể cấu hình (ghi results/exp/E16_sparrow_params.jsonl)
PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python experiments/sparrow_params.py --cases set_000266.json:18 set_000590.json:15 set_000923.json:32 set_000040.json:8 --time 40 --variants free ortho4 --seeds 2
# solver đầy đủ với engine sparrow
PYTHONPATH="I:/pylibs/spyrrow;$PYTHONPATH" python solver.py ../data/ITHackathon/train/set_000300.json out.json --time 100 -v --override '{"engine": "sparrow"}'
```

Biến thể trong `sparrow_params.py`:
- `free`, `ortho4`, `deg45`, `deg180`;
- `mrr4`: 4 góc vuông quanh góc hộp bao nhỏ nhất của mảnh;
- `mix8`: ortho4 ∪ mrr4;
- `w2`;
- `o4x2` / `o4x4`: 2 / 4 tiến trình song song với seed khác nhau, lấy min;
- `conc`, `samp`.

## 6. Job đang chạy (cập nhật mỗi khi đổi)

| Job | Tài khoản / kernel | Nội dung | Đẩy lúc | Trạng thái | Thu kết quả |
|---|---|---|---|---|---|
| E14 | nguyenminhtric | dev2: inc vs inc+rr | 14/12 23:12 | **XONG, đã gộp + ghi log** | — |
| E15 | khiemvn `nest-e15-sparrow-dev2-p1/p2/p3` | dev2 3 × 20 ca: A = C1 mặc định vs B = `{"engine": "sparrow"}` (xoay tự do, start 0,5) | 14/12 23:59 | RUNNING (00:23), dự kiến xong ~01:10 | run `E15_A_c1_dev2_t100`, `E15_B_sparrow_dev2_t100` |
| E16 | cục bộ | biến thể góc | 15/12 | **XONG** | `results/exp/E16_sparrow_params.jsonl` |
| E17 | nguyenminhtric `nest-e17-orient-dev2-h1/h2` | dev2 2 × 30 ca: A `{"engine": "sparrow", "sp_orient": "free"}` vs B `{"engine": "sparrow", "sp_orient": "mrr4"}` | 15/12 00:37 | đã đẩy, dự kiến xong ~02:20 | run `E17_A_spfree_dev2_t100`, `E17_B_spmrr4_dev2_t100` (dataset `nguyenminhtric/nest-wheels` đã tạo) |

## 7. Việc tiếp theo (theo thứ tự ưu tiên)

1. **Thu E14, E15**: tải output, gộp records, chạy `compare_runs.py`, ghi vào 05 + mục 4 / 6 ở đây.
   - Nếu E15 B thắng rõ (sign test, 0 lỗi strict, wall max < 100 s): chuẩn bị đổi mặc định sang engine sparrow.
2. **Thu E17** (sparrow-free vs sparrow-mrr4). Nếu mrr4 thắng thì cấu hình chốt = engine sparrow + mrr4.
   - Lưu ý: E15 nhánh B dùng xoay tự do (code lúc đẩy). Tổng hợp C1 → sparrow-mrr4 ≈ E15 + E17.
3. Đo `o4x2` / `o4x4` (song song nhiều seed) để biết có nên chạy song song ở bước n khó không.
4. **Xác nhận cuối trên `holdout2`** (152 ca, dùng 1 lần): C1 vs engine sparrow cấu hình chốt.
   - Đạt thì đổi `DEFAULT_CFG` thành `{"engine": "sparrow", ...}`, giữ đường cũ làm fallback.
   - Cập nhật README, AI_DISCLOSURE (khai báo sparrow / spyrrow / jagua-rs + giấy phép), `requirements.txt` thêm
     `spyrrow==0.10.0`.
   - Test, tag `C2`.
5. Tùy chọn: dừng sớm khi n+1 vô vọng (thời gian chạy là tiêu chí phụ). Cần dữ liệu `wmin_fail` để đặt ngưỡng.
6. Việc của đội (không tự làm):
   - điền AI_DISCLOSURE;
   - quyết định push lịch sử `dev/p0`;
   - hỏi BTC: strict vs raw, cách đo thời gian, checker chính thức, môi trường chạy có cài được gói pip có wheel không.
     **Rủi ro cần hỏi:** nếu máy chấm không cài được spyrrow thì solver tự rơi về C1 (đã có fallback + test).

## 8. Rủi ro / điều cần nhớ

- **Môi trường chấm chưa công bố.** Nếu thiếu spyrrow, engine tự fallback về C1 (đã test với ca vượt trần). Nên ghi
  `spyrrow` vào `requirements.txt` khi chốt.
- **sparrow không tất định theo máy** (dừng theo thời gian). Seed cố định chỉ tất định khi dùng `max_evaluations`.
- `min_items_separation = 1.02` (chừa 0,02 mm). Mọi lời giải đều qua validator strict trước khi nhận.
- **Thời gian:** ladder dùng hết ngân sách (≈ 95 s với --time 100). Giới hạn cứng của đề là 120 s.
- **holdout150 đã dùng.** Mọi quyết định mới: chọn trên dev2, xác nhận trên holdout2.
- Không chạy 2 benchmark đo thời gian song song trên laptop (chỉ 4 lõi thật).
