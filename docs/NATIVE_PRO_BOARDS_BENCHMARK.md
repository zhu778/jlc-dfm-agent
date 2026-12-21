# Native JLCEDA Pro Multi-Board Stress Benchmark (4 Real OSHWHub Projects)

To verify real-world robustness beyond synthetic test cases, `jlc-dfm-agent` was stress-tested against **4 real open-source JLCEDA Pro projects** downloaded directly from OSHWHub (spanning **4-layer, 6-layer, and 10-layer** boards, up to **947 components / 24,122 tracks / 2,052 vias / 190 copper pours**). All third-party `.epro2`/`.eprj3` files are kept locally outside this repository to respect licenses and repo size.

## 1. Benchmark Matrix

| Board (OSHWHub Source) | License | Layers | Size (mm) | Comps / Pads / Tracks / Vias / Pours | Parse + Scan Time | Auto-Fix & Native DRC Highlights |
| :--- | :--- | :---: | :---: | :--- | :---: | :--- |
| **[`pix-esp32-p4`](https://oshwhub.com/li-chuang-kai-fa-ban/project_tboybngb)** (官方 6 层 AI 示例) | MIT | 6 | `38.0 x 30.0` | `134 / 490 / 1749 / 237 / 76` | `0.09s + 0.16s` | `silkscreen_over_pad`: `6 → 2` (4 fixed), 4-invariant `PASS`, Native `PCB_Drc`: **`PASS (categories=0)`**, visual diff exported |
| **[`立创·实战派ESP32-S3开发板`](https://oshwhub.com/li-chuang-kai-fa-ban/li-chuang-shi-zhan-pai-esp32-s3-kai-fa-ban)** | GPL 3.0 | 4 | `64.0 x 36.0` | `180 / 628 / 1532 / 216 / 25` | `0.07s + 0.16s` | `silkscreen_over_pad`: **`100 → 5`** (**95 fixed**), 4-invariant `PASS`, Native `PCB_Drc`: **`PASS (categories=0)`**, visual diff exported |
| **[`ESP-HDMI-Bridge`](https://oshwhub.com/esp-college/esp-hdmi-bridge)** | GPL 3.0 | 4 | `50.0 x 40.0` | `96 / 325 / 974 / 430 / 12` | `0.05s + 0.10s` | `board_edge_clearance`: **`11 → 7`** (4 `GND` pours `ie2862/2866/2867/2868` auto-shrunk `>= 0.30 mm`), 4-invariant `PASS`, `format_valid=True`, visual diff exported |
| **[`立创·泰山派3M（RK3576）开发板`](https://oshwhub.com/li-chuang-kai-fa-ban/project_gzzvrwqn)** | CC BY-NC-SA 4.0 | **10** | `85.0 x 57.0` | **`947 / 3778 / 24122 / 2052 / 190`** | **`0.76s + 2.26s`** | Full 10-layer BGA/0201/QFN motherboard parsed & scanned in **3.02s**; `pad_clearance` **`0` false positives (`PASS`)** |

## 2. Six Real-World `.epcb2` / CLI Edge Cases Uncovered & Fixed
Blind-testing against real OSHWHub production boards uncovered 6 subtle format edge cases that synthetic fixtures never triggered:

1. **Rectangular `BOARD_OUTLINE` (`["R", x, y, w, h, ...]`)** (`pix-esp32-p4`, `泰山派 RK3576`): Expanded `"R"` path primitives into closed 5-point rectangles in `eprj3_parser._extract_poly_points`.
2. **Bottom-Side Component Mirroring (`layerId == 2`)** (`pix-esp32-p4`): Aligned bottom-side affine transform to EasyEDA Pro's `scaleY = -1` before rotation (`ly = -ly` and negated `padAngle`), eliminating `348` false `pad_clearance` errors.
3. **Non-Zero Footprint `CANVAS` Origin (`originX`, `originY`)** (`泰山派 RK3576`): Subtracted per-footprint `CANVAS` origin before rotating pads, eliminating **`1,111` false `pad_clearance` errors** on 0402/0201/QFN/BGA packages (`1,111 → 0`, `PASS`).
4. **Arc Sweep Angles (`ARC`/`CARC`) & Multi-Segment Chained Outlines** (`实战派 ESP32-S3`, `ESP-HDMI-Bridge`): Skipped leading sweep angles in `ARC`/`CARC` paths and added `shapely.ops.polygonize` chaining for multi-segment Layer 11 outlines, restoring exact `64 x 36 mm` and `50 x 40 mm` board polygons.
5. **Up-to-32-Layer Inner Copper Support** (`泰山派 RK3576`): Expanded `COPPER_LAYER_IDS` to `{1, 2} | {15..46}`, capturing all 10 copper layers and all `24,122` tracks.
6. **Real Copper Pours (`POURED`/`FILL`) vs Keepouts (`PROHIBIT`) + Non-`PCB1` Visual Diff**: Distinguished `PROHIBIT` keepout regions from real copper pours (restoring `76 / 25 / 12 / 190` pours across the 4 boards) and auto-resolved arbitrary `.epcb2` document titles in `reporter/visual_diff.py`.
