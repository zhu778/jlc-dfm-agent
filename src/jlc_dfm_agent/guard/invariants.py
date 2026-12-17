"""Invariant checks ensuring auto-fix never corrupts netlists or board geometry."""

from __future__ import annotations

from pydantic import BaseModel
from shapely.geometry import Polygon

from jlc_dfm_agent.dfm_engine import DfmReport
from jlc_dfm_agent.eprj3_parser import PcbModel


class InvariantResult(BaseModel):
    passed: bool
    reasons: list[str] = []


def _total_fails(report: DfmReport) -> int:
    return sum(m.violation_count for m in report.metrics if m.status == "fail")


def _outline_area(model: PcbModel) -> float | None:
    closed = [o for o in model.outlines if o.closed and len(o.points_mm) >= 4]
    if not closed:
        return None
    return float(Polygon(closed[0].points_mm).area)


def verify_invariants(
    before: PcbModel,
    after: PcbModel,
    before_report: DfmReport,
    after_report: DfmReport,
    allow_new_outline: bool = True,
) -> InvariantResult:
    """Verify component/netlist conservation, outline stability, and monotonic improvement."""
    reasons: list[str] = []

    # 1. Component count & designator set
    if len(before.components) != len(after.components):
        reasons.append(f"器件数量变化: {len(before.components)} -> {len(after.components)}")
    else:
        b_des = sorted(c.designator for c in before.components)
        a_des = sorted(c.designator for c in after.components)
        if b_des != a_des:
            reasons.append("器件位号集合发生非预期改变")

    # 2. Netlist set conservation
    if set(before.nets) != set(after.nets):
        reasons.append(f"网络集合不一致: 差集={set(before.nets) ^ set(after.nets)}")

    # 3. Board outline conservation (unless we deliberately added a missing outline)
    b_area = _outline_area(before)
    a_area = _outline_area(after)
    if b_area is not None:
        if a_area is None:
            reasons.append("原有闭合板框丢失")
        elif abs(a_area - b_area) / max(b_area, 1e-6) > 0.01:
            reasons.append(f"板框面积非预期改变: {b_area:.2f} -> {a_area:.2f} mm^2")
    elif not allow_new_outline and a_area is not None:
        reasons.append("未授权新增板框")

    # 4. Monotonic DFM convergence (no regression in total fail count, no new failing rule)
    b_fails = _total_fails(before_report)
    a_fails = _total_fails(after_report)
    if a_fails > b_fails:
        reasons.append(f"DFM 违规总数未收敛反增: {b_fails} -> {a_fails}")

    b_by_id = {m.rule_id: m for m in before_report.metrics}
    for m in after_report.metrics:
        prev = b_by_id.get(m.rule_id)
        if prev and m.status == "fail" and prev.status != "fail":
            reasons.append(f"修复引入了新的违规规则: {m.rule_id} ({m.violation_count} 处)")

    return InvariantResult(passed=len(reasons) == 0, reasons=reasons)
