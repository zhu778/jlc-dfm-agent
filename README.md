# JLC-DFM-Agent

[![CI](https://github.com/zhu778/jlc-dfm-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/zhu778/jlc-dfm-agent/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Live Models](https://img.shields.io/badge/LIVE__API-6%20Vendors%2024%2F24%20(100%25)-14b8a6)
[![Bilibili Demo](https://img.shields.io/badge/Bilibili-2K%2060fps%20演示视频-fb7299)](https://www.bilibili.com/video/BV1edSuz8EUL/)

#嘉立创EDA AI生态热身赛

> 📺 **项目实机演示视频（2K 60fps）**：[3秒扫完10层主板，一键修111处DFM隐患！嘉立创EDA专业版AI Agent（B站）](https://www.bilibili.com/video/BV1edSuz8EUL/)

基于 **嘉立创 EDA 专业版 CLI（`lceda-pro`）** 与 **`.eprj3` / `.epro2` 工程文件** 的 AI 辅助 DFM / DRC 闭环审查与自动修复 Agent（AI Agent 赛道）。

### 真实多层板闭环修复效果（立创·实战派 ESP32-S3 四层板：硬违规 `11 → 0`，丝印告警 `100 → 0`，自动修复 `111` 项）

![JLC-DFM-Agent 实战派 ESP32-S3 修复前后对比看板](docs/assets/esp32_s3_dashboard.png)

### 6 家主流大模型同版本干净实测（Google / DeepSeek / 阿里云 Qwen / 智谱 GLM / 月之暗面 Kimi / 百度千帆：`24/24` 100% 满通）

![JLC-DFM-Agent 6 厂商同版本实测看板](docs/assets/eval_6vendor_dashboard.png)

---

## 一、项目定位与核心能力

针对个人与中小团队在 PCB 打样/贴片（SMT）前常遇到的“EDA 自带 DRC 零报错，但仍不符合板厂制板与钢网工艺边界”痛点，本项目构建了一套**可配置工艺档位 + 精确几何计算 + 分层闭环自动修复 + 原子快照回滚**的自动化 Agent 工作流：

1. **真实接入嘉立创 EDA CLI**：通过无头会话与 `invoke` 脚本直接读取/修改工程、触发铺铜刷新与原生 `SCH_Drc` / `PCB_Drc` 二次复核。
2. **14 项全链路规则引擎（DFM 制板 + DFA 组装 + IPC-2221 载流）**：覆盖 2/4/6/32 层板框、线宽、线距、焊盘净距、过孔/焊环/厚径比、板边铺铜、丝印压焊盘，以及 **SMT 盘中孔吸锡风险（`via_in_pad`）**、**器件返修间距（`component_spacing` < 0.35mm）** 和 **IPC-2221 电源轨载流估算（`power_trace_ampacity`）**。
3. **分层闭环修复与安全回滚**：支持**同网络/同层线宽一致性对齐**（消除“同一条回路有宽有细”）、铺铜自动内缩与丝印 8 方向避让；存在物理死锁时拒绝强改并输出最低成本工艺升档建议；每次修改前生成 SHA-256 原子快照，4 道不变量失败自动回滚。
4. **多模型厂商同版本兼容性验证与离线深色交互看板**：支持 `jlc-dfm demo --open` 一行生成离线深色矢量 SVG 对比看板（`report.html`），并内置 11 家厂商统一评测框架（已干净实测 6 家 24/24 全 100%）及标准 **MCP Server（`jlc-dfm mcp`）**。

---

## 二、立项目标验收表

| 编号 | 验收目标 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| T1 | 环境自检与 EDA CLI 适配层（`jlc-dfm doctor`） | 已完成 | 检测 `JLCEDA Pro`、PowerShell 7、KiCad CLI、Playwright |
| T2 | `.eprj3` 工程解析与几何数据提取 | 已完成 | 解析板框、走线、焊盘、过孔与网络，单位精确换算为 mm |
| T3 | 嘉立创多工艺档位 DFM/DRC 规则扫描（`jlc-dfm scan`） | 已完成 | 基于 Shapely 几何计算与 `rules/jlc_profiles.yaml` 输出量化报告 |
| T4 | 分层闭环自动修复 + 快照回滚 + DRC 二次复核（`jlc-dfm fix`） | 已完成 | Tier 1-3 修复、死锁工艺升档建议、4 道不变量回滚、原生 `PCB_Drc` 复核全通 |
| T5 | 至少 3 个可运行真实工程案例（2 层/4 层/异常回滚） | 已完成 | 已含 555 基准板、可修复板、间距微调板、死锁回滚板、`05_4layer_board`、KiCad 多层板及官方 6 层板 [`pix-esp32-p4`](docs/NATIVE_6LAYER_BENCHMARK.md) |
| T6 | 多模型厂商同任务兼容性实测记录（`jlc-dfm eval`） | 已完成 | 已完成 **6 家主流厂商（24/24 全 100%）**同版本干净实测（Google、DeepSeek、阿里云 Qwen、智谱 GLM、月之暗面 Kimi、百度千帆 ERNIE），详见 [COMPATIBILITY.md](COMPATIBILITY.md) |

---

## 三、快速开始

### 1. 环境要求
- Windows 10/11
- 嘉立创 EDA 专业版客户端（已测试 `V4.1.128`）
- Python 3.11+（推荐 3.12）
- PowerShell 7（推荐，避免 PowerShell 5.1 管道编码问题）

### 2. 一行零安装体验（推荐大众评审 / 快速试用）
```powershell
# 无需 git clone 或手动建虚拟环境，一行命令自动修复内置示例并弹出深色交互看板：
uvx --from git+https://github.com/zhu778/jlc-dfm-agent jlc-dfm demo --open
```

### 3. 本地开发安装与完整命令
```powershell
# 创建虚拟环境并安装（支持从本地 wheelhouse 离线安装）
python -m venv .venv
.\.venv\Scripts\Activate.ps1
# 安装（含 dev 测试与多模型 llm 适配器；仅离线运行可改为 pip install -e ".[dev]"）
pip install -e ".[dev,llm]"

# 一行体验：自动修复示例板并在浏览器打开深色交互式对比看板 (report.html)
jlc-dfm demo --open

# 运行环境自检
jlc-dfm doctor

# 扫描 .eprj3 工程或直接扫描从立创开源广场导出的 .epro2 单文件
jlc-dfm scan examples/02_case1_fixable
jlc-dfm unpack board.epro2 -o ./board_eprj3   # 解包为可编辑 .eprj3 目录

# 执行分层闭环自动修复 + 嘉立创原生 DRC 复核 + 导出视觉对照报告
jlc-dfm fix examples/02_case1_fixable --verify-native --visual-diff -o outputs/case1

# 启动 AI Agent Tool-Calling 闭环会话
jlc-dfm agent examples/02_case1_fixable --vendor mock --model mock-react-v1

# 运行多模型同版本评测并生成 COMPATIBILITY.md
jlc-dfm eval --mode mock

# 启动 MCP Server（stdio JSON-RPC 2.0，供 Claude Code / Cursor / Antigravity 直接接入）
jlc-dfm mcp

# 运行单元测试（无本机嘉立创专业版或 easyeda-viewer 时自动跳过原生集成用例，跨机 100% 绿灯）
pytest -v
```

### 3. MCP Server 一键接入（Claude Code / Cursor / Antigravity）
在宿主客户端的 MCP 配置中添加以下条目即可直接调用全部 7 个确定性 EDA/DFM 工具（`inspect_circuit_context`、`inspect_drc_root_cause`、`scan_board`、`apply_dfm_fix`、`propose_craft_upgrade`、`verify_native_drc`、`rollback_snapshot`）：

```json
{
  "mcpServers": {
    "jlc-dfm-agent": {
      "command": "jlc-dfm",
      "args": ["mcp"]
    }
  }
}
```

---

## 四、内置测试案例与逐项复现预期结果

仓库内置 **7 个可运行 `.eprj3` 工程**（位于 `examples/`），覆盖 2 层/4 层、常规修复、间距微调、物理死锁工艺升档、语义锁网与回滚重规划：

| 案例目录 | 测试场景 | 运行命令 | 预期结果 |
| :--- | :--- | :--- | :--- |
| `examples/01_ne555_breathing_led` | 2 层基准板（零误改） | `jlc-dfm scan examples/01_ne555_breathing_led` | `passed=True`，0 项硬违规，Agent 零误改退出 |
| `examples/02_case1_fixable` | 细线宽 + 小过孔/焊环 | `jlc-dfm fix examples/02_case1_fixable --verify-native -o outputs/case1` | 修复前 `FAIL` → 修复后 `PASS`，4 道不变量 `PASS`，原生 `PCB_Drc` `PASS (categories=0)` |
| `examples/03_case2_spacing_nudge` | 线间安全间距违规 | `jlc-dfm fix examples/03_case2_spacing_nudge -o outputs/case2` | Tier 2 间距微调消除 `min_trace_clearance`，修复后 `PASS` |
| `examples/04_case3_deadlock_upgrade` | 过孔焊环与间距物理死锁 | `jlc-dfm fix examples/04_case3_deadlock_upgrade -o outputs/case3` | 识别 `DEADLOCK` 不强改，自动输出最低成本工艺升档建议（如升级至 `jlc_4layer_standard` / `jlc_6layer_precision`） |
| `examples/05_4layer_board` | 4 层板自动识别与内层规则 | `jlc-dfm fix examples/05_4layer_board -o outputs/case5` | 自动匹配 `jlc_4layer_standard`，修复内层线宽与间距违规至 `PASS` |
| `examples/06_agent_semantic_lock` | 非典型名 USB 差分对语义锁网 | `jlc-dfm agent examples/06_agent_semantic_lock --vendor mock` | 识别 TYPE-C `A6/A7` 连接的 `NET_12`/`NET_13` 并锁定（`SKIPPED_LOCKED`），仅修复普通信号 `SIG_GPIO` |
| `examples/07_agent_rollback_replan` | 冲突回滚与归因重规划 | `jlc-dfm agent examples/07_agent_rollback_replan --vendor mock` | 调用 `inspect_drc_root_cause` 归因，修复可调网络 `SIG_AUX1/2`，死锁网络标记 `DEADLOCK` |

> 💡 提示：`jlc-dfm fix` 会原地修改目标工程目录（并在 `.jlc_dfm_work/snapshots/` 留存快照）。重复复现时建议先复制示例目录，或直接运行 `jlc-dfm demo --open` 在临时副本中体验完整闭环与深色交互看板。

### 真实多层板与官方 6 层板压测报告
- **4 块真实嘉立创专业版开源板卡盲测（4/6/10 层）**：覆盖官方 6 层板 [`pix-esp32-p4`](docs/NATIVE_6LAYER_BENCHMARK.md)（硬违规 `1→0`、丝印 `6→0`）、`立创·实战派ESP32-S3`（硬违规 `11→0`、丝印 `100→0`，自动修复 **111 项**，原生 DRC `0` 报错，并检出 22 处盘中孔与 12 对返修间距预警）、`ESP-HDMI-Bridge`（4 块 GND 铺铜自动内缩，检出 36 处 QFN 散热盘中孔）与 10 层 `立创·泰山派3M (RK3576)` 主板（947 器件 / 24,122 走线，3.02s 直扫 `.epro2`），详见 [docs/NATIVE_PRO_BOARDS_BENCHMARK.md](docs/NATIVE_PRO_BOARDS_BENCHMARK.md)。
- **真实开源 KiCad 多层板压测**：覆盖 `StickHub`、`RoyalBlue54L-Feather`（6 层）、`CM5 Minima`、`Protocentral Pulse v4`，详见 [docs/REAL_BOARD_BENCHMARK.md](docs/REAL_BOARD_BENCHMARK.md)。
- **多模型厂商同版本实测记录**：Google (`gemini-3.5-flash-lite`)、DeepSeek (`deepseek-chat`)、阿里云 (`qwen-plus`)、智谱 (`glm-4-flash`)、月之暗面 (`kimi-k2.6`)、百度千帆 (`ernie-5.5-flash-preview`) **6 家厂商均实测 4/4 (100%)**（`dirty=False` 干净版本留档），含单板 Token、估算成本与深色交互看板 `outputs/eval_dashboard.html`，详见 [COMPATIBILITY.md](COMPATIBILITY.md)。

---

## 五、现有限制与使用边界
1. **依赖本地桌面客户端**：`verify_native_drc` 与 `lceda-pro doctor` 需要 Windows 本地安装 **嘉立创 EDA 专业版 `4.1.70+`**（实测 `4.1.128`），纯网页版无法替代。
2. **仅做安全几何调整，不替代全自动重布线**：面对高密度 BGA 扇出或物理死锁，工具优先触发原子回滚并给出工艺升档建议，不会盲目破坏电气连接。
3. **不覆盖电磁/热仿真与 3D 渲染**：遵循嘉立创 CLI 能力边界，当前聚焦板级 DFM 几何规则、语义锁网、安全修复与原生 DRC 闭环验证。

---

## 六、目录结构

```text
jlc-dfm-agent/
├── src/jlc_dfm_agent/   # 核心源码（CLI、EDA 适配层、.eprj3 解析、DFM 规则、修复器、Agent 与 Eval）
├── tests/               # pytest 单元测试、原生 DRC 与无头渲染集成测试
├── rules/               # 嘉立创工艺档位规则配置（YAML）
├── config/              # 多模型厂商接入模板（providers.example.yaml）
├── examples/            # 可运行测试工程（2层基准/可修复/微调/死锁/4层板）
├── scripts/             # 测试集生成与真实开源多层板压测脚本
├── docs/                # 压测报告与官方文档（REAL_BOARD_BENCHMARK.md / NATIVE_6LAYER_BENCHMARK.md / OFFICIAL_CONTEST_GUIDE.md）
├── demos/               # VHS 演示录制脚本（cli_demo.tape）
├── SKILL.md             # Agent Skill 规范文件
├── COMPATIBILITY.md     # 多模型厂商同版本兼容性实测记录
├── pyproject.toml
├── LICENSE
└── README.md
```
