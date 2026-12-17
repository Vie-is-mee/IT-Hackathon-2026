"""Bộ giao diện chuẩn (Pillar 2 — chuẩn hóa hợp đồng cho Web Demo & mở rộng Vòng Chung kết 24+ giờ).

Các dataclass thuần túy này tách biệt tầng giao tiếp/telemetry khỏi nội bộ `sparrow_engine.py`,
và TUYỆT ĐỐI không được đưa vào payload ký HMAC checkpoint của `solver.py`.
"""
from dataclasses import dataclass, field
import math
from typing import Any, Callable, Dict, List, Optional


@dataclass(frozen=True)
class ProblemSpec:
    """Biểu diễn chuẩn hóa bất biến của một bài toán xếp rập đầu vào."""
    L: float
    W: float
    n_types: int
    total_qty: int
    set_area: float
    upper_bound: int
    has_circles: bool
    max_vertices: int
    mode: str = "research"
    warnings: tuple = ()

    @classmethod
    def from_validator_spec(cls, spec: Dict[str, Any], ub: int) -> "ProblemSpec":
        types = spec["types"]
        return cls(
            L=float(spec["L"]),
            W=float(spec["W"]),
            n_types=len(types),
            total_qty=sum(int(t["qty"]) for t in types.values()),
            set_area=float(spec["set_area"]),
            upper_bound=int(ub),
            has_circles=any(bool(t["circle"]) for t in types.values()),
            max_vertices=max((len(t["verts"]) for t in types.values() if t["verts"] is not None), default=0),
            mode=str(spec.get("mode", "research")),
            warnings=tuple(spec.get("warnings") or ()),
        )


@dataclass
class SolveConfig:
    """Cấu hình thực thi giải một bài toán (tránh phụ thuộc trạng thái toàn cục trong các luồng gọi mới)."""
    time_limit: float = 100.0
    workers: Optional[int] = None
    reserve: float = 3.0
    verbose: bool = False
    input_mode: str = "research"
    overrides: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProgressEvent:
    """Sự kiện tiến độ đã kiểm chứng phát ra từ tiến trình cha (tuyệt đối không gọi từ tiến trình con).

    `kind` chuẩn:
      - `job_started`, `engine_selected`, `attempt_started`, `incumbent_validated`,
        `frontier_updated`, `rescue_started`, `rescue_finished`, `job_completed`.
    """
    kind: str
    elapsed_s: float
    engine: str = ""
    n_best: int = 0
    n_try: Optional[int] = None
    w_best_mm: Optional[float] = None
    detail: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        def _clean(v):
            if isinstance(v, float):
                return v if math.isfinite(v) else None
            if isinstance(v, dict):
                return {str(k): _clean(val) for k, val in v.items()}
            if isinstance(v, (list, tuple)):
                return [_clean(val) for val in v]
            return v
        try:
            el = float(self.elapsed_s)
            el_s = 0.0 if not math.isfinite(el) else round(max(0.0, el), 3)
        except (OverflowError, TypeError, ValueError):
            el_s = 0.0
        wb = None
        if self.w_best_mm is not None:
            try:
                w_f = float(self.w_best_mm)
                if math.isfinite(w_f):
                    wb = round(w_f, 3)
            except (OverflowError, TypeError, ValueError):
                wb = None
        return {
            "kind": self.kind,
            "elapsed_s": el_s,
            "engine": self.engine,
            "n_best": int(self.n_best),
            "n_try": self.n_try,
            "w_best_mm": wb,
            "detail": self.detail,
            "extra": _clean(dict(self.extra)) if self.extra else {},
        }


@dataclass
class SolveResult:
    """Kết quả chuẩn hóa đầu ra kèm báo cáo kiểm định strict và siêu dữ liệu vận hành."""
    output: Dict[str, Any]
    check: Dict[str, Any]
    elapsed_s: float
    engine_used: str
    workers_used: Optional[int] = None
    events: List[Dict[str, Any]] = field(default_factory=list)


ProgressCallback = Callable[[ProgressEvent], None]


def safe_emit_progress(cb: Optional[ProgressCallback], event: ProgressEvent) -> None:
    """Phát sự kiện tiến độ an toàn ở tiến trình cha: lỗi trong callback tuyệt đối không làm sập solver."""
    if cb is None:
        return
    try:
        cb(event)
    except Exception:
        pass
