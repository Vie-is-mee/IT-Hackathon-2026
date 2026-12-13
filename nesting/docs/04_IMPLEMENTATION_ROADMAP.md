# 04 — Implementation roadmap

Mốc: hạn đăng ký/nộp vòng loại **20/12/2026 23:59** (thể lệ Điều 8); vòng loại BGK chấm ý tưởng 21/12; chung kết 26–27/12.
Mốc nội bộ đề xuất: freeze ứng viên vòng loại 19/12 tối; nộp trước 20/12 18:00.

## DAG ưu tiên
```
P0 (Stage 1)  validator ─┬─► raster-safety ─┬─► deadline/incumbent ─► B0-fixed benchmark (E00) ─► GATE P0
              tests ─────┘                  └─► dump đã kiểm ─┘
P1 (Stage 2)  E01 res/back  ─┐
              E02 góc/thứ tự ├─► successive halving trên dev60 ─► chọn ≤ 2 thay đổi thắng ─► B1
              E03 compaction ┘
P2 (Stage 3)  E04 K-target / E05 LNS đuôi tấm (chọn 1) ; fast path mảnh nhỏ (tròn/chữ nhật lưới đều)
P3 (Stage 4)  holdout150 trên ứng viên đã freeze ; README/AI_DISCLOSURE/thuyết minh theo số liệu thật ; web hiển thị
```

| ID | Việc | Ưu tiên | Người phụ trách | Đầu ra | Done khi | Fallback |
|---|---|---|---|---|---|---|
| T0.1 | Validator độc lập + test | P0 | (điền) | `validator.py`, `tests/test_validator.py` | xong 14/12 | — |
| T0.2 | Raster an toàn với tròn | P0 | | `solver.py`, `compact.py`, `tests/test_raster_safety.py` | xong 14/12 | — |
| T0.3 | Deadline cứng + incumbent + dump đã kiểm | P0 | | `solver.py`, `tests/test_solver_p0.py` | test subprocess pass, wall ≤ T+2 | rollback về B0 + chỉ validator cuối |
| T0.4 | Harness + splits | P0 | | `benchmarks/` | xong 14/12 | — |
| T0.5 | E00: B0 vs B0-fixed legacy20 | P0 | | `results/runs/E00_*` | số liệu trong Decision Log | — |
| T1.x | E01–E03 | P1 | | run + quyết định | gate §5 protocol | giữ B0-fixed |
| T2.x | E04 hoặc E05 | P2 | | | | giữ B1 |
| T3.1 | Holdout + tài liệu nộp | P3 | | hồ sơ B1–B6 cập nhật số thật | trước 20/12 18:00 | nộp B0-fixed |
| T3.2 | Câu hỏi BTC (00 §3) | P0 | trưởng nhóm | email/fanpage | có trả lời | áp dụng giả định strict |

Không làm trước: tính năng chung kết chưa công bố (chỉ ghi điểm mở rộng ở `01 §6`).
