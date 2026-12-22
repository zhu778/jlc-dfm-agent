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


def test_extract_poly_rect_arc_and_chained_outline() -> None:
    from jlc_dfm_agent.eprj3_parser import _extract_poly_points

    rect_pts, rect_closed = _extract_poly_points(["R", 0, 1000, 2000, 1000, 0, 50])
    assert rect_closed is True
    assert len(rect_pts) == 5
    assert round(rect_pts[2][0], 2) == 50.8 and round(rect_pts[2][1], 2) == 0.0

    arc_pts, _ = _extract_poly_points([0, 100, "ARC", 90, 100, 0, "L", 500, 0, "CARC", 90, 600, 100])
    assert len(arc_pts) == 4
    assert round(arc_pts[1][0], 3) == 2.54 and round(arc_pts[1][1], 3) == 0.0

    # Chained multi-segment outline reconstructed via polygonize
    model = PcbModel(
        project_name="chained_outline",
        project_dir=".",
        pcb_file="PCB1.epcb2",
        copper_layers=[1, 2],
        components=[],
        pads=[],
        tracks=[],
        vias=[],
        outlines=[
            OutlinePoly(id="s1", points_mm=[(0.0, 0.0), (20.0, 0.0)], closed=False),
            OutlinePoly(id="s2", points_mm=[(20.0, 0.0), (20.0, 10.0)], closed=False),
            OutlinePoly(id="s3", points_mm=[(20.0, 10.0), (0.0, 10.0)], closed=False),
            OutlinePoly(id="s4", points_mm=[(0.0, 10.0), (0.0, 0.0)], closed=False),
        ],
        nets=[],
        board_bbox_mm=(0.0, 0.0, 20.0, 10.0),
    )
    rep = run_dfm_scan(model, select_profile(model, "jlc_2layer_standard"))
    by_id = {m.rule_id: m for m in rep.metrics}
    assert by_id["board_outline"].status == "pass"


def test_epro2_direct_parse_canvas_origin_bottom_mirror_and_pours(tmp_path: Path) -> None:
    import json
    import zipfile

    epru_lines = [
        '{"type":"DOCHEAD","ticket":1}||{"docType":"FOOTPRINT","uuid":"fp1"}|',
        '{"type":"CANVAS","ticket":2}||{"originX":100,"originY":0}|',
        '{"type":"PAD","ticket":3,"id":"p1"}||{"num":"1","layerId":1,"centerX":100,"centerY":50,"padAngle":0,"defaultPad":{"padType":"RECT","width":20,"height":10}}|',
        '{"type":"DOCHEAD","ticket":4}||{"docType":"PCB","uuid":"pcb1"}|',
        '{"type":"META","ticket":5}||{"title":"CustomBoard","board":"b1"}|',
        '{"type":"LAYER","ticket":6,"id":"[\\"LAYER\\",1]"}||{"layerName":"Top","use":true}|',
        '{"type":"LAYER","ticket":7,"id":"[\\"LAYER\\",2]"}||{"layerName":"Bottom","use":true}|',
        '{"type":"LAYER","ticket":8,"id":"[\\"LAYER\\",22]"}||{"layerName":"GND09","use":true}|',
        '{"type":"POLY","ticket":9,"id":"o1"}||{"layerId":11,"path":["R",0,1000,1000,1000,0,0]}|',
        '{"type":"COMPONENT","ticket":10,"id":"c1"}||{"layerId":2,"x":500,"y":500,"angle":0}|',
        '{"type":"ATTR","ticket":11,"id":"a1"}||{"parentId":"c1","key":"Designator","value":"U1"}|',
        '{"type":"ATTR","ticket":12,"id":"a2"}||{"parentId":"c1","key":"Footprint","value":"fp1"}|',
        '{"type":"LINE","ticket":13,"id":"l1"}||{"layerId":22,"netName":"GND","startX":100,"startY":100,"endX":300,"endY":100,"width":10}|',
        '{"type":"REGION","ticket":14,"id":"r_prohibit"}||{"layerId":1,"regionType":"PROHIBIT","path":[["R",100,200,50,50,0,0]]}|',
        '{"type":"POURED","ticket":15,"id":"p_gnd"}||{"layerId":2,"netName":"GND","path":[["R",100,900,800,800,0,0]]}',
    ]
    epro2_path = tmp_path / "sample_board.epro2"
    with zipfile.ZipFile(epro2_path, "w") as zf:
        zf.writestr("project2.json", json.dumps({"title": "sample_board"}))
        zf.writestr("sample_board.epru", "\n".join(epru_lines))

    model = parse_eprj3(epro2_path)
    assert model.project_name == "sample_board"
    assert 22 in model.copper_layers
    assert len(model.tracks) == 1
    # PROHIBIT region excluded; POURED copper included
    assert len(model.pours) == 1 and model.pours[0].id == "p_gnd"
    # Pad local (100 - originX=100, 50) = (0, 50) -> bottom mirror ly=-50 -> (500, 450) mil = (12.7, 11.43) mm
    assert len(model.pads) == 1
    assert model.pads[0].layer_id == 2
    assert abs(model.pads[0].x_mm - 12.7) < 1e-3
    assert abs(model.pads[0].y_mm - 11.43) < 1e-3
