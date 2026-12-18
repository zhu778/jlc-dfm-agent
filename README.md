# JLC-DFM-Agent

#嘉立创EDA AI生态热身赛

基于 **嘉立创 EDA 专业版 CLI（`lceda-pro`）** 与 **`.eprj3` 工程文件** 的 AI 辅助 DFM / DRC 闭环审查与自动修复 Agent（AI Agent 赛道）。

---

## 一、项目定位与核心能力

针对个人与中小团队在 PCB 打样/贴片（SMT）前常遇到的“EDA 自带 DRC 零报错，但仍不符合板厂制板与钢网工艺边界”痛点，本项目构建了一套**可配置工艺档位 + 精确几何计算 + 分层闭环自动修复 + 原子快照回滚**的自动化 Agent 工作流：

1. **真实接入嘉立创 EDA CLI**：通过无头会话与 `invoke` 脚本直接读取/修改工程、触发铺铜刷新与原生 `SCH_Drc` / `PCB_Drc` 二次复核。
2. **Schema 驱动的工艺规则引擎**：支持嘉立创 2 层 / 4 层 / 6 层板工艺边界配置，输出带精确坐标、图元 ID、余量与严重度分级的结构化 DFM 报告。
3. **分层闭环修复与安全回滚**：可安全自动调整的内容原地修复并重跑 DRC；存在物理空间死锁（如焊环与间距互锁）时不盲目破坏电气连接，而是给出工艺升档/换料建议；每次修复前自动保留快照，校验失败自动回滚。
4. **多模型厂商同版本兼容性验证**：统一任务卡与评测脚本，支持多家全球大模型厂商在同一版本、同一组测试工程下的实测对比。

---

## 二、立项目标验收表

| 编号 | 验收目标 | 状态 | 说明 |
| :--- | :--- | :--- | :--- |
| T1 | 环境自检与 EDA CLI 适配层（`jlc-dfm doctor`） | 已完成 | 检测 `JLCEDA Pro`、PowerShell 7、KiCad CLI、Playwright |
| T2 | `.eprj3` 工程解析与几何数据提取 | 已完成 | 解析板框、走线、焊盘、过孔与网络，单位精确换算为 mm |
| T3 | 嘉立创多工艺档位 DFM/DRC 规则扫描（`jlc-dfm scan`） | 已完成 | 基于 Shapely 几何计算与 `rules/jlc_profiles.yaml` 输出量化报告 |
| T4 | 分层闭环自动修复 + 快照回滚 + DRC 二次复核（`jlc-dfm fix`） | 已完成 | Tier 1-3 修复、死锁工艺升档建议、4 道不变量回滚、原生 `PCB_Drc` 复核全通 |
| T5 | 至少 3 个可运行真实工程案例（2 层/4 层/异常回滚） | 已完成 | 已含 555 基准板、可修复板、间距微调板、死锁回滚板、`05_4layer_board`、KiCad 多层板及官方 6 层板 [`pix-esp32-p4`](docs/NATIVE_6LAYER_BENCHMARK.md) |
| T6 | 多模型厂商同任务兼容性实测记录（`jlc-dfm eval`） | 已完成 | 已完成 Google (`gemini-3.5-flash-lite`)、阿里云 (`qwen-plus`)、智谱 (`glm-4-flash`) `LIVE_API` 实测与 Token/成本统计，详见 [COMPATIBILITY.md](COMPATIBILITY.md) |

---

## 三、快速开始

### 1. 环境要求
- Windows 10/11
- 嘉立创 EDA 专业版客户端（已测试 `V4.1.128`）
- Python 3.11+（推荐 3.12）
- PowerShell 7（推荐，避免 PowerShell 5.1 管道编码问题）

### 2. 安装与自检
```powershell
# 创建虚拟环境并安装（支持从本地 wheelhouse 离线安装）
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 运行环境自检
jlc-dfm doctor

# 扫描 .eprj3 工程 DFM 违规
jlc-dfm scan examples/02_case1_fixable

# 执行分层闭环自动修复 + 嘉立创原生 DRC 复核 + 导出视觉对照报告
jlc-dfm fix examples/02_case1_fixable --verify-native --visual-diff -o outputs/case1

# 启动 AI Agent Tool-Calling 闭环会话
jlc-dfm agent examples/02_case1_fixable --vendor mock --model mock-react-v1

# 运行多模型同版本评测并生成 COMPATIBILITY.md
jlc-dfm eval --mode mock

# 运行单元测试（含 JLCEDA Pro 原生 DRC 与 easyeda-viewer 无头渲染测试）
pytest -v
```

---

## 四、目录结构

```text
jlc-dfm-agent/
├── src/jlc_dfm_agent/   # 核心源码（CLI、EDA 适配层、.eprj3 解析、DFM 规则、修复器、Agent 与 Eval）
├── tests/               # pytest 单元测试、原生 DRC 与无头渲染集成测试
├── rules/               # 嘉立创工艺档位规则配置（YAML）
├── config/              # 多模型厂商接入模板（providers.example.yaml）
├── examples/            # 可运行测试工程（2层基准/可修复/微调/死锁/4层板）
├── scripts/             # 测试集生成与真实开源多层板压测脚本
├── docs/                # 真实开源多层板与官方 6 层板压测报告（REAL_BOARD_BENCHMARK.md / NATIVE_6LAYER_BENCHMARK.md）
├── demos/               # VHS 演示录制脚本（cli_demo.tape）
├── SKILL.md             # Agent Skill 规范文件
├── COMPATIBILITY.md     # 多模型厂商同版本兼容性实测记录
├── pyproject.toml
├── LICENSE
└── README.md
```
