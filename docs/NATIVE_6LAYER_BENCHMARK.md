# Native 6-Layer Benchmark: `pix-esp32-p4` (Official OSHWHub Example)

## 1. Board Overview
- **Source**: Official OSHWHub 6-layer AI design example [`pix-esp32-p4`](https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb) (`ProPrj_pix-esp32-p4_2026-12-18.epro2` converted to `.eprj3` workspace `USB Display.epcb2`, kept local outside git)
- **Profile**: `jlc_6layer_precision` (嘉立创 6 层板精密工艺)
- **Copper Layers**: `6`
- **Board Size**: `38.0 x 30.0 mm`
- **Design Scale**: `134` components, `490` pads, `1749` tracks, `237` vias, `80` nets

## 2. Real-World Parser & Visual-Diff Bugs Uncovered & Fixed
Testing directly against the official 6-layer native JLCEDA Pro board exposed three real-world `.epcb2` / CLI edge cases that synthetic fixtures missed:
1. **Rectangular `BOARD_OUTLINE` (`["R", x, y, w, h, ...]`)**: `eprj3_parser._extract_poly_points` previously treated `"R"` tokens as generic coordinate pairs, producing an unclosed 3-point triangle (`board_outline: FAIL`). Fixed to expand `"R"` into a closed 5-point rectangle (`38.0 x 30.0 mm`, `board_outline: PASS`, `board_edge_clearance: 0.3220 mm PASS`).
2. **Bottom-Side Component Mirroring (`layerId == 2`)**: `eprj3_parser._transform_point` previously negated `lx` instead of `ly` for bottom-side components (e.g., `U3` `TLV62569DBVR`), causing `348` false-positive `pad_clearance` collisions. Aligning with JLCEDA Pro's `scaleY = -1` before rotation (`ly = -ly` and negated `padAngle`) reduced `pad_clearance` violations from `348` to `0` (`0.1550 mm` min clearance, `PASS`), matching native JLCEDA Pro `PCB_Drc`.
3. **Non-`PCB1` Document Auto-Resolution**: `reporter/visual_diff.py` previously defaulted `--doc` to `"PCB1"`. Added `_resolve_doc_name()` to auto-detect `pcb/*.epcb2` stems (e.g. `USB Display`), enabling `jlc-dfm fix --visual-diff` on arbitrarily named boards.

## 3. End-to-End Pipeline Results (`run_id: 20261218_173916`)
- **Command**: `jlc-dfm fix <work_copy> --profile jlc_6layer_precision --verify-native --visual-diff -o outputs/pix_esp32_p4`
- **4-Invariant Guard**: `PASS` (no rollback)
- **JLCEDA Pro Native `PCB_Drc`**: `PASS` (`format_valid=True`, `categories=0`)

| Rule ID | Check | Before | After | Measured (mm) |
| :--- | :--- | :--- | :--- | :--- |
| `board_outline` | 板框完整性检查 | PASS (0) | PASS (0) | `38.0 x 30.0 mm` |
| `min_trace_width` | 最小线宽检查 | PASS (0) | PASS (0) | `0.1600` (limit `0.0762`) |
| `min_via_hole` | 最小过孔孔径 | PASS (0) | PASS (0) | `0.2000` (limit `0.1500`) |
| `min_via_diameter` | 最小过孔外径 | PASS (0) | PASS (0) | `0.4000` (limit `0.3000`) |
| `min_via_annular_ring` | 过孔最小焊环 | PASS (0) | PASS (0) | `0.1000` (limit `0.0750`) |
| `min_trace_clearance` | 线间最小安全间距 | PASS (0) | PASS (0) | `0.1522` (limit `0.0762`) |
| `pad_clearance` | 走线/过孔与焊盘安全间距 | PASS (0) | PASS (0) | `0.1550` (limit `0.0762`) |
| `board_edge_clearance` | 铜箔距板边安全距离 | PASS (0) | PASS (0) | `0.3220` (limit `0.3000`) |
| `silkscreen_over_pad` | 丝印压焊盘检查 | WARN (6) | WARN (2) | `4` fixed (`e49` `'C10'`, `e57` `'C12'`, `e93` `'C21'`, `e287` `'J101'`) |
| `inner_layer_min_trace_width` | 内层最小线宽检查 | PASS (0) | PASS (0) | `0.1600` (limit `0.0762`) |
| `via_aspect_ratio` | 过孔厚径比检查 | PASS (0) | PASS (0) | `8.00:1` (limit `10.7:1`) |

## 4. Visual Diff
- Before: [`outputs/pix_esp32_p4/images/before.png`](../outputs/pix_esp32_p4/images/before.png)
- After: [`outputs/pix_esp32_p4/images/after.png`](../outputs/pix_esp32_p4/images/after.png)
- Full report: [`outputs/pix_esp32_p4/report.md`](../outputs/pix_esp32_p4/report.md)
