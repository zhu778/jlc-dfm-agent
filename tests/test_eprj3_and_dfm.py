"""Tests for .eprj3 parsing and Shapely-based DFM rule scanning."""

from pathlib import Path

from jlc_dfm_agent.dfm_engine import run_dfm_scan, select_profile
from jlc_dfm_agent.eprj3_parser import OutlinePoly, PcbModel, TrackSeg, ViaItem, parse_eprj3

EXAMPLE_555 = Path(__file__).resolve().parents[1] / "examples" / "01_ne555_breathing_led"


def test_parse_555_eprj3_fixture() -> None:
    model = parse_eprj3(EXAMPLE_555)
    assert len(model.components) == 18
    assert len(model.pads) == 64
    assert len(model.silkscreens) == 18
    assert any(c.designator == "U1" for c in model.components)
    assert len(model.tracks) > 0
    assert len(model.outlines) >= 1
    assert model.board_bbox_mm is not None
    assert "VBUS" in model.nets
    assert "GND" in model.nets


def test_dfm_scan_555_board() -> None:
    model = parse_eprj3(EXAMPLE_555)
    profile = select_profile(model, "jlc_2layer_standard")
    report = run_dfm_scan(model, profile)
    assert report.copper_layer_count == 2
    assert report.passed is True
    by_id = {m.rule_id: m for m in report.metrics}
    assert by_id["board_outline"].status == "pass"
    assert by_id["min_trace_width"].status == "pass"
    assert by_id["min_trace_clearance"].status == "pass"
    assert by_id["pad_clearance"].status == "pass"


def test_dfm_detects_thin_trace_and_annular_ring_violation() -> None:
    model = PcbModel(
        project_name="synthetic_bad",
        project_dir=".",
        pcb_file="PCB1.epcb2",
        copper_layers=[1, 2],
        components=[],
        pads=[],
        tracks=[
            TrackSeg(id="t1", net="A", layer_id=1, x1_mm=2.0, y1_mm=2.0, x2_mm=8.0, y2_mm=2.0, width_mm=0.08),
            TrackSeg(id="t2", net="B", layer_id=1, x1_mm=2.0, y1_mm=2.15, x2_mm=8.0, y2_mm=2.15, width_mm=0.10),
        ],
        vias=[
            ViaItem(id="v1", net="A", x_mm=5.0, y_mm=5.0, hole_mm=0.25, diameter_mm=0.40, annular_ring_mm=0.075),
        ],
        outlines=[
            OutlinePoly(id="o1", points_mm=[(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)], closed=True),
        ],
        nets=["A", "B"],
        board_bbox_mm=(0.0, 0.0, 10.0, 10.0),
    )
    profile = select_profile(model, "jlc_2layer_standard")
    report = run_dfm_scan(model, profile)
    assert report.passed is False
    by_id = {m.rule_id: m for m in report.metrics}
    assert by_id["min_trace_width"].status == "fail"
    assert by_id["min_trace_width"].violation_count == 2
    assert by_id["min_via_hole"].status == "fail"
    assert by_id["min_via_annular_ring"].status == "fail"
    assert by_id["min_trace_clearance"].status == "fail"
