# 01 — Kiến trúc hiện tại, bất biến và lộ trình tách module

Nguyên tắc: không viết lại. Giữ `solver.py / compact.py / checker.py` và CLI
`python solver.py input.json output.json --time T --workers K [-v]`. Chỉ tách module khi một thí nghiệm cần.

## 1. Kiến trúc sau P0 (đúng với mã nhánh `dev/p0`)

```
solver.py  (tiến trình chính)
  T_ENTRY = time.time()             # trước khi import numpy
  main: load_json_strict(input) ─► solve(inp, T, workers, t_start=T_ENTRY)
        solve:
          hard     = T_ENTRY + T − reserve(2 s)      # coordinator dừng cứng
          deadline = hard − 1 s                      # worker dừng mềm
          spawn K Process(_proc_main) ──► Queue ◄── ("ckpt"| "final"| "error", wid, result)
          vòng nhận đến khi đủ final hoặc tới `hard` ─► terminate + join worker còn sống
          select_valid(inp, results)  # validator độc lập; gỡ bộ lỗi; fallback rỗng
        dump(out, path, inp): ghi tạm (allow_nan=False) → đọc lại JSON chặt → validator → os.replace

worker (mỗi tiến trình con)
  vòng greedy (≤ 40% thời gian): random_config → Packer(res) → Packer.run(U, order, deadline, group)
        Packer.run: sinh mục lười theo nhóm bộ; FFT tìm vị trí; hết giờ ⇒ trả các bộ đã đủ (anytime)
  report("ckpt", best greedy)                       # incumbent sớm, không mất nếu improve treo
  compact.improve: Layout.compact (trượt vector) ↔ Layout.raster + Packer.run(1) thêm bộ
  return best

validator.py  (oracle độc lập, không import solver)
  load_json_strict, validate_input, fit_rigid, check, gap_violations (AABB thật + exact), score_output
checker.py    (tương thích ngược: check → validator.check; check_b0 = bản lỗi để test)
benchmarks/run_bench.py  (subprocess, hard timeout 120 s kill cả cây, RSS đỉnh, strict+raw, manifest, resume)
```

## 2. Bất biến (được test giữ)

| Bất biến | Kiểm bởi |
|---|---|
| Lời giải ghi ra luôn qua validator độc lập (hoặc rỗng) | `select_valid`, `dump(inp=…)`, `test_solver_p0.py` |
| Đỉnh xuất = đỉnh gốc sau xoay + dời, cùng thứ tự | `Orientation.place`, validator `fit_rigid` |
| Mặt nạ raster phủ mọi tâm ô cách hình thật ≤ g/2 + h√2/2 | `test_raster_safety.py` |
| Chỉ bộ hoàn chỉnh được đưa ra; bộ hỏng bị gỡ khỏi lưới | `Packer.run`, validator kiểm số lượng |
| Kết quả validator không phụ thuộc thứ tự placements | `test_broadphase_matches_bruteforce_and_permutation` |
| Tiến trình kết thúc ≤ T + ~1–2 s kể cả worker treo/crash | `test_cli_worker_*` (đo thực tế, xem Decision Log) |

## 3. Mô hình dữ liệu hiện có (không đổi ở P0)
- `Packer.types[i]`: `id, qty, circle, radius, verts (np.ndarray gốc), area, oris[list[Orientation]]`.
- `Orientation`: `angle, local (đỉnh đã xoay, bbox về (0,0)), w, h, pad, mask/ring (float32), mh, mw`.
- Lời giải lưới: `full: {set_idx: [(ori, cx, cy), …]}` (cx, cy theo ô lưới). Lời giải vector: `Layout` (sets, oris, pos, geoms, rad).
- Kết quả worker: `(n, −used_length, output_dict, cfg)`.

## 4. Kiến trúc đích có điều kiện (chỉ làm khi thí nghiệm cần)

| Thành phần (master prompt §4) | Hiện ở đâu | Khi nào tách |
|---|---|---|
| ProblemSpec / ConstraintPolicy | `validator.validate_input` trả spec; solver vẫn dùng dict | khi đề chung kết thêm ràng buộc (hướng vải, lỗi vải, nhiều tấm) |
| GeometryKernel | rải rác ở `validator`, `compact.Layout.ok` | khi E03/E06 cần contact candidates |
| RasterKernel | `Orientation`, `Packer._eval_window` | E01 (đo FFT/cache) |
| PlacementEngine (transaction) | `Packer.run` + `Layout.add_set` | E04/E05 (K mục tiêu, LNS) |
| StrategyPortfolio / Scheduler | `random_config` + vòng worker | E07 |
| IndependentValidator / IncumbentManager | `validator.py`, `select_valid`, Queue checkpoint | **đã có (P0)** |
| BenchmarkHarness | `benchmarks/run_bench.py` | đã có; thêm manifest split ở Stage 2 |

## 5. ADR

- **ADR-001 (14/12)** Validator là file riêng không import solver, để lỗi solver không lây sang oracle. Checker B0 giữ dưới tên `check_b0` chỉ cho test.
- **ADR-002 (14/12)** Dùng điểm **strict** (mọi lỗi ⇒ n = 0) để ra quyết định cho đến khi BTC làm rõ; lưu cả raw.
- **ADR-003 (14/12)** Worker chuyển từ `Pool.map` sang `Process + Queue` để có checkpoint và dừng cứng; deadline truyền bằng `time.time()` (đồng hồ chung giữa tiến trình), coordinator dùng `time.time()` cùng mốc `T_ENTRY`.
- **ADR-004 (14/12)** `--time` = ngân sách end-to-end tính từ lúc tiến trình bắt đầu; mặc định giữ 100 s (chừa 20 s cho máy chấm chậm/khởi động). Chỉ nâng lên 110 khi đã đo overhead trên máy gần với máy chấm.
- **ADR-005 (14/12)** Mặt nạ tròn tính chính xác; polygon giữ buffer GEOS với q tính từ cận sagitta (≤ 0,9·SAFETY) — giữ nguyên q = 8 ở res 2–4 để không đổi hành vi trên dữ liệu thật.

## 6. Điểm mở rộng cho chung kết (chưa cài, chỉ ghi chỗ cắm)
- Chính sách góc (hướng canh sợi / góc rời rạc): `candidate_angles` + `Orientation`.
- Vùng cấm trên vải (lỗi vải): khởi tạo `grid` của `Packer.run` (đã nhận `grid=`) + validator thêm kiểm vùng cấm.
- Khe/kích thước khác: `GAP`, `L/W` đang là hằng/thuộc tính — validator đã đọc L/W từ input.
- Nhiều tấm/nhu cầu nhiều loại bộ: lớp ngoài gọi `Packer.run` theo từng tấm.
