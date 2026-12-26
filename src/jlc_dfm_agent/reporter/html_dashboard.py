"""Offline dark-mode interactive SVG + metrics HTML dashboards for JLC-DFM-Agent."""

from __future__ import annotations

import html
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

from jlc_dfm_agent.adapters.eda_cli import NativeDrcResult
from jlc_dfm_agent.dfm_engine import DfmReport, MetricResult
from jlc_dfm_agent.eprj3_parser import PcbModel
from jlc_dfm_agent.fixer.engine import FixResult

if TYPE_CHECKING:
    from jlc_dfm_agent.eval.runner import EvalSuiteReport


def _net_color(net: str) -> str:
    u = net.upper()
    if not u:
        return "#64748b"
    if "GND" in u or u in ("VSS", "AGND", "DGND", "PGND"):
        return "#10b981"  # emerald green
    if any(k in u for k in ("VBUS", "5V", "+5", "VCC", "VIN", "VBAT", "PWR")):
        return "#f97316"  # orange
    if any(k in u for k in ("3V3", "3.3V", "VDD", "1V8", "1V2", "0V9")):
        return "#06b6d4"  # cyan
    if any(k in u for k in ("USB", "DP", "DN", "D+", "D-", "HDMI", "MIPI", "CLK", "XTAL", "NET_12", "NET_13")):
        return "#eab308"  # amber highlight for high-speed
    return "#a855f7"  # violet signal


def _pcb_bbox(model: PcbModel) -> tuple[float, float, float, float]:
    if model.board_bbox_mm is not None:
        return model.board_bbox_mm
    xs: list[float] = []
    ys: list[float] = []
    for t in model.tracks:
        xs.extend((t.x1_mm, t.x2_mm))
        ys.extend((t.y1_mm, t.y2_mm))
    for p in model.pads:
        xs.append(p.x_mm)
        ys.append(p.y_mm)
    for v in model.vias:
        xs.append(v.x_mm)
        ys.append(v.y_mm)
    if not xs or not ys:
        return (0.0, 0.0, 50.0, 30.0)
    return (min(xs), min(ys), max(xs), max(ys))


def _render_pcb_svg(model: PcbModel, report: DfmReport, svg_id: str) -> str:
    min_x, min_y, max_x, max_y = _pcb_bbox(model)
    w = max(max_x - min_x, 1.0)
    h = max(max_y - min_y, 1.0)
    pad = max(w, h) * 0.06

    def sy(y: float) -> float:
        # Flip Y so SVG renders Y-up PCB coords right-side up
        return (max_y + min_y) - y

    vb = f"{min_x - pad:.3f} {min_y - pad:.3f} {w + 2 * pad:.3f} {h + 2 * pad:.3f}"
    parts: list[str] = [
        f'<svg id="{svg_id}" class="pcb-svg" viewBox="{vb}" xmlns="http://www.w3.org/2000/svg" preserveAspectRatio="xMidYMid meet">',
    ]

    # 1. Board outline
    for o in model.outlines:
        if len(o.points_mm) >= 2:
            pts_str = " ".join(f"{x:.3f},{sy(y):.3f}" for x, y in o.points_mm)
            tag = "polygon" if o.closed and len(o.points_mm) >= 4 else "polyline"
            fill = "#0f1722" if tag == "polygon" else "none"
            parts.append(
                f'<{tag} points="{pts_str}" fill="{fill}" stroke="#334155" stroke-width="{max(w, h) * 0.004:.3f}" />'
            )

    # 2. Copper pours (cap to keep huge boards fast in browser)
    for pr in model.pours[:120]:
        if len(pr.points_mm) >= 3:
            pts_str = " ".join(f"{x:.3f},{sy(y):.3f}" for x, y in pr.points_mm)
            col = _net_color(pr.net)
            net_esc = html.escape(pr.net, quote=True)
            parts.append(
                f'<polygon class="prim" data-net="{net_esc}" points="{pts_str}" fill="{col}" fill-opacity="0.08" '
                f'stroke="{col}" stroke-opacity="0.28" stroke-width="{max(w, h) * 0.002:.3f}"><title>Pour {html.escape(pr.id)} ({net_esc}) L{pr.layer_id}</title></polygon>'
            )

    # 3. Pads
    for p in model.pads[:1500]:
        col = _net_color(p.net)
        net_esc = html.escape(p.net, quote=True)
        pw = max(p.width_mm, 0.2)
        ph = max(p.height_mm, 0.2)
        cx, cy = p.x_mm, sy(p.y_mm)
        parts.append(
            f'<rect class="prim" data-net="{net_esc}" x="{cx - pw / 2:.3f}" y="{cy - ph / 2:.3f}" '
            f'width="{pw:.3f}" height="{ph:.3f}" rx="{min(pw, ph) * 0.15:.3f}" fill="{col}" fill-opacity="0.45" '
            f'stroke="{col}" stroke-width="{max(w, h) * 0.0015:.3f}">'
            f'<title>{html.escape(p.designator)}.{html.escape(p.pad_num)} ({net_esc}) L{p.layer_id}</title></rect>'
        )

    # 4. Tracks (sample gracefully if > 5000 on 10-layer motherboards)
    tracks = model.tracks
    step = max(1, len(tracks) // 4500) if len(tracks) > 4500 else 1
    for t in tracks[::step]:
        col = _net_color(t.net)
        net_esc = html.escape(t.net, quote=True)
        sw = max(t.width_mm, max(w, h) * 0.0025)
        op = "0.92" if t.layer_id == 1 else ("0.72" if t.layer_id == 2 else "0.45")
        parts.append(
            f'<line class="prim" data-net="{net_esc}" x1="{t.x1_mm:.3f}" y1="{sy(t.y1_mm):.3f}" '
            f'x2="{t.x2_mm:.3f}" y2="{sy(t.y2_mm):.3f}" stroke="{col}" stroke-width="{sw:.3f}" '
            f'stroke-linecap="round" stroke-opacity="{op}">'
            f'<title>Track {html.escape(t.id)} ({net_esc}) w={t.width_mm:.3f}mm L{t.layer_id}</title></line>'
        )

    # 5. Vias
    for v in model.vias[:1200]:
        col = _net_color(v.net)
        net_esc = html.escape(v.net, quote=True)
        cx, cy = v.x_mm, sy(v.y_mm)
        r_out = max(v.diameter_mm / 2.0, max(w, h) * 0.003)
        r_in = max(v.hole_mm / 2.0, r_out * 0.45)
        parts.append(
            f'<g class="prim" data-net="{net_esc}"><circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r_out:.3f}" fill="{col}" fill-opacity="0.85" />'
            f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r_in:.3f}" fill="#0b0f14" />'
            f'<title>Via {html.escape(v.id)} ({net_esc}) hole={v.hole_mm:.3f}mm dia={v.diameter_mm:.3f}mm</title></g>'
        )

    # 6. Silkscreen designators (subtle labels)
    font_sz = max(w, h) * 0.018
    for s in model.silkscreens[:160]:
        if s.text:
            parts.append(
                f'<text class="silk" x="{s.x_mm:.3f}" y="{sy(s.y_mm):.3f}" fill="#94a3b8" fill-opacity="0.65" '
                f'font-size="{font_sz:.3f}" font-family="ui-monospace,Consolas,monospace" text-anchor="middle">'
                f'{html.escape(s.text[:10])}</text>'
            )

    # 7. Violation markers (red pulsing rings for fail, amber for warn)
    v_rad = max(w, h) * 0.018
    v_sw = max(w, h) * 0.004
    for m in report.metrics:
        if m.status not in ("fail", "warn"):
            continue
        vcol = "#ef4444" if m.status == "fail" else "#f59e0b"
        for v in m.violations[:120]:
            if v.x_mm is None or v.y_mm is None:
                continue
            net_esc = html.escape(v.net, quote=True)
            parts.append(
                f'<circle class="viol viol-{m.status}" data-net="{net_esc}" cx="{v.x_mm:.3f}" cy="{sy(v.y_mm):.3f}" '
                f'r="{v_rad:.3f}" fill="{vcol}" fill-opacity="0.18" stroke="{vcol}" stroke-width="{v_sw:.3f}">'
                f'<title>[{m.rule_id}] {html.escape(v.message)}</title></circle>'
            )

    parts.append("</svg>")
    return "\n".join(parts)


def _metric_bar_card(title: str, sub: str, before_val: float, after_val: float, unit: str, higher_is_better: bool = True) -> str:
    mx = max(abs(before_val), abs(after_val), 1e-6)
    b_pct = max(4.0, min(100.0, (max(before_val, 0.0) / mx) * 100.0))
    a_pct = max(4.0, min(100.0, (max(after_val, 0.0) / mx) * 100.0))
    fmt = "{:.3f}" if unit == "mm" else "{:.0f}"
    b_txt = f"{fmt.format(before_val)} {unit}".strip()
    a_txt = f"{fmt.format(after_val)} {unit}".strip()
    after_cls = "bar-teal"
    if not higher_is_better and after_val > before_val:
        after_cls = "bar-warn"
    return f"""
    <div class="metric-card">
      <div class="metric-head"><span>{html.escape(title)}</span><span class="metric-sub">{html.escape(sub)}</span></div>
      <div class="bar-row"><span class="bar-lbl">修复前</span><div class="bar-track"><div class="bar-fill bar-blue" style="width:{b_pct:.1f}%"></div></div><span class="bar-val">{html.escape(b_txt)}</span></div>
      <div class="bar-row"><span class="bar-lbl">修复后</span><div class="bar-track"><div class="bar-fill {after_cls}" style="width:{a_pct:.1f}%"></div></div><span class="bar-val">{html.escape(a_txt)}</span></div>
    </div>
    """


def write_fix_dashboard_html(
    res: FixResult,
    before_model: PcbModel,
    after_model: PcbModel,
    out_html: Path,
    native_drc: NativeDrcResult | None = None,
) -> Path:
    """Render an offline dark-mode interactive SVG + dual-bar DFM diff dashboard."""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    before_svg = _render_pcb_svg(before_model, res.before_report, "svg-before")
    after_svg = _render_pcb_svg(after_model, res.after_report, "svg-after")

    # Top nets for filter pills
    net_counts: Counter[str] = Counter()
    for t in before_model.tracks:
        if t.net:
            net_counts[t.net] += 1
    for m in res.before_report.metrics:
        for v in m.violations:
            for n in v.net.split("/"):
                if n.strip():
                    net_counts[n.strip()] += 5
    top_nets = [n for n, _ in net_counts.most_common(6)]

    b_by_id: dict[str, MetricResult] = {m.rule_id: m for m in res.before_report.metrics}
    a_by_id: dict[str, MetricResult] = {m.rule_id: m for m in res.after_report.metrics}

    b_hard = sum(m.violation_count for m in res.before_report.metrics if m.status == "fail")
    a_hard = sum(m.violation_count for m in res.after_report.metrics if m.status == "fail")
    b_silk = b_by_id["silkscreen_over_pad"].violation_count if "silkscreen_over_pad" in b_by_id else 0
    a_silk = a_by_id["silkscreen_over_pad"].violation_count if "silkscreen_over_pad" in a_by_id else 0
    fixed_cnt = sum(1 for a in res.actions if a.status == "FIXED")

    cards: list[str] = [
        _metric_bar_card("硬违规总数 (FAIL)", "目标 0 项", float(b_hard), float(a_hard), "项", higher_is_better=False),
        _metric_bar_card("丝印压焊盘告警 (WARN)", "避让焊盘开窗", float(b_silk), float(a_silk), "处", higher_is_better=False),
    ]
    for rid, label in [
        ("min_trace_width", "最小线宽"),
        ("min_trace_clearance", "最小异网线距"),
        ("pad_clearance", "走线/过孔与焊盘净距"),
        ("min_via_hole", "最小过孔孔径"),
        ("min_via_annular_ring", "过孔最小焊环"),
        ("board_edge_clearance", "铜箔/铺铜距板边"),
        ("power_trace_ampacity", "最细电源轨线宽 (IPC-2221)"),
    ]:
        bm = b_by_id.get(rid)
        am = a_by_id.get(rid)
        if bm and am and bm.measured_mm is not None and am.measured_mm is not None:
            lim_txt = bm.note if rid == "power_trace_ampacity" and bm.note else (f"下限 {bm.limit_mm:.3f} mm" if bm.limit_mm is not None else "")
            cards.append(_metric_bar_card(label, lim_txt, bm.measured_mm, am.measured_mm, "mm", higher_is_better=True))

    for rid, label, sub in [
        ("via_in_pad", "SMT 盘中孔风险 (DFA)", "未塞孔盖帽易吸锡"),
        ("component_spacing", "器件返修间距 <0.35mm (DFA)", "贴片与返修空间预警"),
    ]:
        bm = b_by_id.get(rid)
        am = a_by_id.get(rid)
        if bm and am and bm.status != "not_applicable":
            cards.append(_metric_bar_card(label, sub, float(bm.violation_count), float(am.violation_count), "处", higher_is_better=False))

    drc_badge = "未执行"
    drc_cls = "pill-dim"
    if native_drc is not None:
        drc_badge = f"{native_drc.status} (cat={native_drc.category_count})"
        drc_cls = "pill-pass" if native_drc.status == "PASS" else "pill-fail"

    inv_rep = getattr(res, "invariant_report", None)
    inv_ok = inv_rep.passed if inv_rep is not None else (not res.rolled_back)
    inv_cls = "pill-pass" if inv_ok else "pill-fail"

    filter_btns = ['<button class="fbtn active" data-filter="__ALL__">全部</button>']
    filter_btns.append('<button class="fbtn" data-filter="__VIOL__">仅看违规红圈</button>')
    for n in top_nets:
        esc = html.escape(n, quote=True)
        filter_btns.append(f'<button class="fbtn" data-filter="{esc}">{html.escape(n)}</button>')

    action_rows: list[str] = []
    for a in res.actions[:40]:
        st_cls = "pill-pass" if a.status == "FIXED" else ("pill-warn" if a.status == "SKIPPED_LOCKED" else "pill-fail")
        action_rows.append(
            f"<tr><td>T{a.tier}</td><td><code>{html.escape(a.rule_id)}</code></td>"
            f"<td><code>{html.escape(a.primitive_id)}</code></td><td>{html.escape(a.net or '-')}</td>"
            f'<td><span class="pill {st_cls}">{html.escape(a.status)}</span></td>'
            f"<td>{html.escape(a.detail)}</td></tr>"
        )
    if not action_rows:
        action_rows.append('<tr><td colspan="6" style="text-align:center;color:#64748b">无自动修复动作</td></tr>')

    upgrade_html = ""
    if res.upgrade_proposals:
        u_items = "".join(
            f"<li><strong>{html.escape(u.target_profile)}</strong> ({html.escape(u.target_profile_name)}) — {html.escape(u.reason)}</li>"
            for u in res.upgrade_proposals
        )
        upgrade_html = f'<div class="panel"><h3>物理死锁与工艺升档建议</h3><ul class="upg-list">{u_items}</ul></div>'

    sz = res.before_report.board_size_mm
    sz_str = f"{sz[0]:.2f} × {sz[1]:.2f} mm" if sz else "未知"

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>JLC-DFM-Agent 闭环修复对比看板 · {html.escape(res.project_name)}</title>
<style>
:root {{ --bg:#0b0f14; --card:#111822; --border:#1e293b; --text:#e2e8f0; --muted:#94a3b8; --blue:#2563eb; --teal:#14b8a6; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:24px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Microsoft YaHei",sans-serif; }}
.wrap {{ max-width:1280px; margin:0 auto; }}
.topbar {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:18px; }}
.title {{ font-size:20px; font-weight:700; letter-spacing:0.2px; }}
.sub {{ color:var(--muted); font-size:13px; margin-top:4px; }}
.badges {{ display:flex; flex-wrap:wrap; gap:8px; }}
.pill {{ display:inline-block; padding:3px 10px; border-radius:999px; font-size:12px; font-weight:600; font-family:ui-monospace,Consolas,monospace; }}
.pill-pass {{ background:rgba(16,185,129,0.16); color:#34d399; border:1px solid rgba(16,185,129,0.35); }}
.pill-fail {{ background:rgba(239,68,68,0.16); color:#f87171; border:1px solid rgba(239,68,68,0.35); }}
.pill-warn {{ background:rgba(245,158,11,0.16); color:#fbbf24; border:1px solid rgba(245,158,11,0.35); }}
.pill-dim {{ background:rgba(148,163,184,0.12); color:#94a3b8; border:1px solid rgba(148,163,184,0.25); }}
.boards {{ display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:14px; }}
@media (max-width:860px) {{ .boards {{ grid-template-columns:1fr; }} }}
.board-box {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:12px; }}
.board-head {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; font-size:14px; font-weight:600; }}
.dot {{ display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:6px; }}
.dot-blue {{ background:var(--blue); }} .dot-teal {{ background:var(--teal); }}
.pcb-svg {{ width:100%; height:300px; background:#090d12; border-radius:8px; border:1px solid #172030; }}
.prim.dimmed {{ opacity:0.08 !important; }}
.toolbar {{ display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px; padding:10px 14px; background:var(--card); border:1px solid var(--border); border-radius:10px; margin-bottom:18px; }}
.filters {{ display:flex; flex-wrap:wrap; gap:6px; }}
.fbtn {{ background:#182230; color:#cbd5e1; border:1px solid #283548; padding:5px 12px; border-radius:8px; font-size:12px; cursor:pointer; }}
.fbtn.active {{ background:var(--blue); color:#fff; border-color:#3b82f6; }}
.legend {{ display:flex; flex-wrap:wrap; gap:12px; font-size:12px; color:var(--muted); }}
.lg {{ display:inline-flex; align-items:center; gap:5px; }}
.lg i {{ width:10px; height:10px; border-radius:3px; display:inline-block; }}
.metrics-grid {{ display:grid; grid-template-columns:1fr 1fr; gap:14px 24px; background:var(--card); border:1px solid var(--border); border-radius:12px; padding:18px; margin-bottom:18px; }}
@media (max-width:860px) {{ .metrics-grid {{ grid-template-columns:1fr; }} }}
.metric-head {{ display:flex; justify-content:space-between; font-size:13px; font-weight:600; margin-bottom:6px; }}
.metric-sub {{ color:var(--muted); font-weight:400; font-size:12px; }}
.bar-row {{ display:grid; grid-template-columns:48px 1fr 92px; align-items:center; gap:10px; margin:5px 0; font-size:12px; }}
.bar-lbl {{ color:var(--muted); }}
.bar-track {{ height:8px; background:#1a2433; border-radius:999px; overflow:hidden; }}
.bar-fill {{ height:100%; border-radius:999px; transition:width 0.3s ease; }}
.bar-blue {{ background:linear-gradient(90deg,#1d4ed8,#3b82f6); }}
.bar-teal {{ background:linear-gradient(90deg,#0d9488,#2dd4bf); }}
.bar-warn {{ background:linear-gradient(90deg,#d97706,#fbbf24); }}
.bar-val {{ text-align:right; font-family:ui-monospace,Consolas,monospace; color:#f1f5f9; }}
.panel {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; margin-bottom:16px; }}
.panel h3 {{ margin:0 0 10px 0; font-size:14px; color:#f8fafc; }}
table {{ width:100%; border-collapse:collapse; font-size:12px; }}
th,td {{ padding:8px 10px; border-bottom:1px solid #1e293b; text-align:left; }}
th {{ color:var(--muted); font-weight:600; }}
code {{ font-family:ui-monospace,Consolas,monospace; color:#93c5fd; }}
.upg-list {{ margin:0; padding-left:18px; font-size:13px; color:#cbd5e1; line-height:1.7; }}
.foot {{ color:#64748b; font-size:12px; text-align:center; margin-top:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="topbar">
    <div>
      <div class="title">JLC-DFM-Agent · {html.escape(res.project_name)}</div>
      <div class="sub">工艺档位: {html.escape(res.before_report.profile_name)} ({html.escape(res.before_report.profile_key)}) · 板框 {sz_str} · {res.before_report.copper_layer_count} 层板 · 批次 {html.escape(res.run_id)}</div>
    </div>
    <div class="badges">
      <span class="pill {'pill-pass' if res.after_report.passed else 'pill-warn'}">DFM: {'PASS' if res.before_report.passed else 'FAIL'} → {'PASS' if res.after_report.passed else 'FAIL'}</span>
      <span class="pill pill-pass">已自动修复 {fixed_cnt} 项</span>
      <span class="pill {inv_cls}">4道不变量: {'PASS' if inv_ok else 'ROLLBACK'}</span>
      <span class="pill {drc_cls}">原生 PCB_Drc: {html.escape(drc_badge)}</span>
    </div>
  </div>

  <div class="boards">
    <div class="board-box">
      <div class="board-head">
        <span><i class="dot dot-blue"></i>修复前 (Before)</span>
        <span style="color:#94a3b8;font-size:12px">硬违规 {b_hard} · 丝印告警 {b_silk}</span>
      </div>
      {before_svg}
    </div>
    <div class="board-box">
      <div class="board-head">
        <span><i class="dot dot-teal"></i>修复后 (After)</span>
        <span style="color:#34d399;font-size:12px">硬违规 {b_hard} → {a_hard} · 丝印告警 {b_silk} → {a_silk}</span>
      </div>
      {after_svg}
    </div>
  </div>

  <div class="toolbar">
    <div class="filters">{''.join(filter_btns)}</div>
    <div class="legend">
      <span class="lg"><i style="background:#f97316"></i>5V/电源</span>
      <span class="lg"><i style="background:#06b6d4"></i>3.3V/低电压轨</span>
      <span class="lg"><i style="background:#10b981"></i>GND 地</span>
      <span class="lg"><i style="background:#eab308"></i>高速/差分</span>
      <span class="lg"><i style="background:#a855f7"></i>普通信号</span>
      <span class="lg"><i style="background:#ef4444;border-radius:50%"></i>DFM 违规</span>
    </div>
  </div>

  <div class="metrics-grid">
    {''.join(cards)}
  </div>

  {upgrade_html}

  <div class="panel">
    <h3>分层自动修复动作明细（展示前 {min(len(res.actions), 40)} / 共 {len(res.actions)} 条）</h3>
    <table>
      <thead><tr><th>Tier</th><th>规则</th><th>图元 ID</th><th>网络</th><th>状态</th><th>说明</th></tr></thead>
      <tbody>{''.join(action_rows)}</tbody>
    </table>
  </div>

  <div class="foot">由 JLC-DFM-Agent 离线矢量几何引擎生成 · #嘉立创EDA AI生态热身赛</div>
</div>
<script>
document.querySelectorAll('.fbtn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.fbtn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const f = btn.dataset.filter;
    document.querySelectorAll('.prim').forEach(el => {{
      if (f === '__ALL__') el.classList.remove('dimmed');
      else if (f === '__VIOL__') el.classList.add('dimmed');
      else {{
        const net = el.dataset.net || '';
        el.classList.toggle('dimmed', net !== f);
      }}
    }});
    document.querySelectorAll('.viol').forEach(el => {{
      if (f === '__ALL__' || f === '__VIOL__') el.style.opacity = '1';
      else {{
        const net = el.dataset.net || '';
        el.style.opacity = net.split('/').includes(f) ? '1' : '0.12';
      }}
    }});
  }});
}});
</script>
</body>
</html>
"""
    out_html.write_text(doc, encoding="utf-8")
    return out_html


def write_eval_dashboard_html(report: EvalSuiteReport, out_html: Path) -> Path:
    """Render an offline dark-mode multi-vendor LLM benchmark dashboard."""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    active = [v for v in report.vendors if v.execution_mode in ("LIVE_API", "DRY_RUN_MOCK")]
    colors = ["#2563eb", "#14b8a6", "#a855f7", "#f97316", "#eab308", "#ec4899"]

    max_tok = max((v.avg_tokens_per_board for v in active), default=1) or 1
    max_cost = max((v.est_cost_cny for v in active), default=0.01) or 0.01

    rate_bars: list[str] = []
    tok_bars: list[str] = []
    cost_bars: list[str] = []
    rows: list[str] = []

    for idx, v in enumerate(active):
        col = colors[idx % len(colors)]
        lbl = f"{v.vendor} / {v.model}"
        rate_bars.append(
            f'<div class="bar-row"><span class="bar-lbl" title="{html.escape(lbl)}">{html.escape(v.vendor)}</span>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{v.pass_rate * 100:.1f}%;background:{col}"></div></div>'
            f'<span class="bar-val">{v.cases_passed}/{v.cases_total} ({v.pass_rate * 100:.0f}%)</span></div>'
        )
        t_pct = max(5.0, (v.avg_tokens_per_board / max_tok) * 100.0)
        tok_bars.append(
            f'<div class="bar-row"><span class="bar-lbl">{html.escape(v.vendor)}</span>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{t_pct:.1f}%;background:{col}"></div></div>'
            f'<span class="bar-val">{v.avg_tokens_per_board:,} tok</span></div>'
        )
        c_pct = max(4.0, (v.est_cost_cny / max_cost) * 100.0) if v.est_cost_cny > 0 else 4.0
        cost_bars.append(
            f'<div class="bar-row"><span class="bar-lbl">{html.escape(v.vendor)}</span>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{c_pct:.1f}%;background:{col}"></div></div>'
            f'<span class="bar-val">¥{v.est_cost_cny:.4f}</span></div>'
        )
        case_pills = " ".join(
            f'<span class="pill {"pill-pass" if c.passed else "pill-fail"}" title="{html.escape(c.detail)}">'
            f'{html.escape(c.case_name.split("_")[0])}: {"PASS" if c.passed else "FAIL"} ({c.duration_ms/1000:.1f}s)</span>'
            for c in v.case_results
        )
        rows.append(
            f"<tr><td><strong>{html.escape(v.vendor)}</strong></td><td><code>{html.escape(v.model)}</code></td>"
            f'<td><span class="pill pill-pass">{html.escape(v.execution_mode)}</span></td>'
            f"<td>{v.cases_passed}/{v.cases_total}</td><td>{v.avg_tokens_per_board:,}</td>"
            f"<td>¥{v.est_cost_cny:.4f}</td><td>{case_pills}</td></tr>"
        )

    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>JLC-DFM-Agent 多模型同版本评测看板</title>
<style>
:root {{ --bg:#0b0f14; --card:#111822; --border:#1e293b; --text:#e2e8f0; --muted:#94a3b8; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:24px; background:var(--bg); color:var(--text); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Microsoft YaHei",sans-serif; }}
.wrap {{ max-width:1180px; margin:0 auto; }}
.title {{ font-size:20px; font-weight:700; }}
.sub {{ color:var(--muted); font-size:13px; margin:6px 0 18px 0; }}
.grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:16px; margin-bottom:18px; }}
@media (max-width:900px) {{ .grid {{ grid-template-columns:1fr; }} }}
.card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px; }}
.card h3 {{ margin:0 0 12px 0; font-size:14px; }}
.bar-row {{ display:grid; grid-template-columns:72px 1fr 98px; align-items:center; gap:8px; margin:8px 0; font-size:12px; }}
.bar-lbl {{ color:var(--muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.bar-track {{ height:8px; background:#1a2433; border-radius:999px; overflow:hidden; }}
.bar-fill {{ height:100%; border-radius:999px; }}
.bar-val {{ text-align:right; font-family:ui-monospace,Consolas,monospace; }}
.pill {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:600; font-family:ui-monospace,Consolas,monospace; margin:2px; }}
.pill-pass {{ background:rgba(16,185,129,0.16); color:#34d399; border:1px solid rgba(16,185,129,0.35); }}
.pill-fail {{ background:rgba(239,68,68,0.16); color:#f87171; border:1px solid rgba(239,68,68,0.35); }}
table {{ width:100%; border-collapse:collapse; font-size:12px; }}
th,td {{ padding:8px 10px; border-bottom:1px solid #1e293b; text-align:left; }}
th {{ color:var(--muted); }}
code {{ font-family:ui-monospace,Consolas,monospace; color:#93c5fd; }}
.foot {{ color:#64748b; font-size:12px; text-align:center; margin-top:14px; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="title">JLC-DFM-Agent · 多模型厂商同版本兼容性实测看板</div>
  <div class="sub">版本: {html.escape(report.git_tag)} (commit {html.escape(report.git_commit)}, dirty={report.git_dirty}) · 评测时间: {html.escape(report.timestamp)} · 模式: {html.escape(report.mode)}</div>
  <div class="grid">
    <div class="card"><h3>闭环任务通过率</h3>{''.join(rate_bars) or '<p style="color:#64748b">暂无实测数据</p>'}</div>
    <div class="card"><h3>单板均值 Token 消耗</h3>{''.join(tok_bars) or '<p style="color:#64748b">暂无实测数据</p>'}</div>
    <div class="card"><h3>单板估算成本 (元)</h3>{''.join(cost_bars) or '<p style="color:#64748b">暂无实测数据</p>'}</div>
  </div>
  <div class="card">
    <h3>逐厂商与逐用例明细</h3>
    <table>
      <thead><tr><th>厂商</th><th>模型</th><th>模式</th><th>通过</th><th>均值 Token</th><th>估算成本</th><th>用例详情</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
  </div>
  <div class="foot">复现命令: jlc-dfm eval --mode {html.escape(report.mode)} · #嘉立创EDA AI生态热身赛</div>
</div>
</body>
</html>
"""
    out_html.write_text(doc, encoding="utf-8")
    return out_html
