---
name: jlc-dfm-agent
description: 基于嘉立创 EDA Pro CLI 与 .eprj3/.epro2 工程的 AI 辅助 PCB DFM/DRC 闭环审查、分层自动修复、MCP 服务与原子回滚 Skill。
---

# JLC-DFM-Agent Skill

#嘉立创EDA AI生态热身赛

## 触发场景
当用户需要对嘉立创 EDA 专业版（`.eprj3` 目录或 `.epro2` 导出文件）执行：
1. 嘉立创 2/4/6/多层板制板工艺边界（板框、线宽、线距、过孔孔径/外径、焊环、板边铜箔/铺铜、丝印压焊盘、厚径比）DFM 扫描；
2. 语义锁网（仅锁定阻抗受控的高速差分对如 USB DP/DN、射频、晶振，不误锁 VBUS/GND）+ 分层自动修复 + 原生 `PCB_Drc.check` 闭环复核；
3. 物理死锁判定与最低成本工艺升档权衡分析。

## 标准工作流
1. **环境自检**：`jlc-dfm doctor`
2. **`.epro2` 解包（可选）**：`jlc-dfm unpack <board.epro2> -o <eprj3_dir>`（`scan` 已原生支持直接传入 `.epro2`）
3. **几何扫描**：`jlc-dfm scan <eprj3_dir_or_epro2> [--profile jlc_2layer_standard|jlc_4layer_standard|jlc_6layer_precision]`
4. **闭环修复与原生验证**：`jlc-dfm fix <eprj3_dir> --verify-native --visual-diff -o outputs/<case>`
5. **Agent 自动编排**：`jlc-dfm agent <eprj3_dir> --vendor <vendor> --model <model>`
6. **MCP Server 接入**：`jlc-dfm mcp`（stdio JSON-RPC 2.0，暴露全部 7 个工具：`inspect_circuit_context`、`inspect_drc_root_cause`、`scan_board`、`apply_dfm_fix`、`propose_craft_upgrade`、`verify_native_drc`、`rollback_snapshot`）

## 安全约束
- 每次修复前必须在 `.jlc_dfm_work/snapshots/` 生成 SHA-256 原子快照。
- 任一不变量（器件数、网络归属、板框守恒、DFM 单调收敛）失败必须自动回滚。
- `locked_nets` 仅用于阻抗受控的高速差分对（如 TYPE-C `A6/A7/B6/B7`）、晶振或射频网络；严禁传入普通电源/地网络（`VBUS/GND/+5V`）或全板网络。
- 物理死锁项（`DEADLOCK`）严禁强改版图，应调用 `propose_craft_upgrade` 输出最低成本工艺升档建议。
