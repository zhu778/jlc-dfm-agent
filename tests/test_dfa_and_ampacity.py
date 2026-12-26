"""Tests for SMT DFA checks (via_in_pad, component_spacing), IPC-2221 ampacity, and dry-run cleanliness."""

from __future__ import annotations

import shutil
from pathlib import Path

from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.eprj3_parser import OutlinePoly, PadItem, PcbModel, TrackSeg, ViaItem
from jlc_dfm_agent.fixer.engine import run_fix

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_dfa_via_in_pad_component_spacing_and_ipc2221() -> None:
    model = PcbModel(
        project_name="dfa_test",
        project_dir=".",
        pcb_file="PCB1.epcb2",
        copper_layers=[1, 2],
        components=[],
        pads=[
            PadItem(id="u1.1", component_id="c1", designator="U1", pad_num="1", net="+5V", layer_id=1, x_mm=10.0, y_mm=10.0, width_mm=1.0, height_mm=1.0),
            # U2 pad placed 0.20mm away from U1 pad (< 0.35mm rework spacing)
            PadItem(id="u2.1", component_id="c2", designator="U2", pad_num="1", net="GND", layer_id=1, x_mm=11.2, y_mm=10.0, width_mm=1.0, height_mm=1.0),
        ],
        tracks=[
            # Very thin 0.10mm VBUS track -> IPC-2221 1oz ΔT=10°C outer ampacity ~0.45A (< 0.50A warn)
            TrackSeg(id="t_vbus", net="VBUS", layer_id=1, x1_mm=2.0, y1_mm=5.0, x2_mm=10.0, y2_mm=5.0, width_mm=0.10),
        ],
        vias=[
            # Via placed directly inside U1.1 SMD pad -> via_in_pad warn
            ViaItem(id="v_in_pad", net="+5V", x_mm=10.0, y_mm=10.0, hole_mm=0.3, diameter_mm=0.5, annular_ring_mm=0.1),
        ],
        outlines=[OutlinePoly(id="o1", points_mm=[(0, 0), (30, 0), (30, 20), (0, 20), (0, 0)], closed=True)],
        nets=["+5V", "GND", "VBUS"],
        board_bbox_mm=(0.0, 0.0, 30.0, 20.0),
    )
    rep = run_dfm_scan(model, select_profile(model, "jlc_2layer_standard"))
    by_id = {m.rule_id: m for m in rep.metrics}

    assert by_id["via_in_pad"].status == "warn"
    assert by_id["via_in_pad"].violation_count == 1

    assert by_id["component_spacing"].status == "warn"
    assert by_id["component_spacing"].violation_count == 1
    assert abs((by_id["component_spacing"].measured_mm or 0.0) - 0.20) < 1e-2

    assert by_id["power_trace_ampacity"].status == "warn"
    assert by_id["power_trace_ampacity"].violation_count == 1
    assert "IPC-2221" in by_id["power_trace_ampacity"].title


def test_dry_run_does_not_create_work_dir(tmp_path: Path) -> None:
    proj = tmp_path / "case3"
    shutil.copytree(EXAMPLES / "04_case3_deadlock_upgrade", proj, ignore=shutil.ignore_patterns(".jlc_dfm_work"))
    run_fix(proj, dry_run=True)
    assert not (proj / ".jlc_dfm_work").exists()
