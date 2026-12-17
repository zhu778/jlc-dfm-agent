---
name: jlc-dfm-agent
description: 基于嘉立创 EDA Pro CLI 与 .eprj3 工程的 AI 辅助 PCB DFM/DRC 闭环审查、分层自动修复与原子回滚 Skill。
---

# JLC-DFM-Agent Skill

#嘉立创EDA AI生态热身赛

## 触发场景
当用户需要对嘉立创 EDA 专业版（`.eprj3`）工程执行：
1. 嘉立创 2/4/6 层制板工艺边界（线宽、线距、过孔孔径/外径、焊环、板边距）DFM 扫描；
2. 分层自动修复与原生 `PCB_Drc.check` 闭环复核；
3. 物理死锁判定与工艺升档权衡分析。

## 标准工作流
1. **环境自检**：`jlc-dfm doctor`
2. **几何扫描**：`jlc-dfm scan <eprj3_dir> [--profile jlc_2layer_standard|jlc_4layer_standard|jlc_6layer_precision]`
3. **闭环修复与原生验证**：`jlc-dfm fix <eprj3_dir> --verify-native -o outputs/<case>`
4. **Agent 自动编排**：`jlc-dfm agent <eprj3_dir> --vendor <vendor> --model <model>`

## 安全约束
- 每次修复前必须在 `.jlc_dfm_work/snapshots/` 生成 SHA-256 原子快照。
- 任一不变量（器件数、网络归属、板框守恒、DFM 单调收敛）失败必须自动回滚。
- 物理死锁项（`DEADLOCK`）严禁强改版图，应输出最低成本工艺升档建议。
