# 多模型厂商同版本兼容性实测记录 (COMPATIBILITY)

- **评测时间**: `2026-12-24 10:40:22`
- **作品版本**: `v0.6.0-beta-3-geeb57b0` (`commit eeb57b0`, `dirty=False`)
- **复现命令**: `jlc-dfm eval --mode live`

## 一、真实 API 实测记录 (`LIVE_API`)

| 厂商 | 模型名称与版本 | 状态 | 通过用例 | 通过率 | 单板均值 Token | 估算成本 (元) |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| `google` | `gemini-3.5-flash-lite` | `LIVE_API` | 4/4 | 100% | 20912 | ¥0.0000 |
| `deepseek` | `deepseek-chat` | `LIVE_API` | 4/4 | 100% | 25750 | ¥0.2060 |
| `qwen` | `qwen-plus` | `LIVE_API` | 4/4 | 100% | 21448 | ¥0.1716 |
| `zhipu` | `glm-4-flash` | `LIVE_API` | 4/4 | 100% | 18793 | ¥0.0000 |
| `moonshot` | `kimi-k2.6` | `LIVE_API` | 4/4 | 100% | 16920 | ¥0.1354 |
| `baidu` | `ernie-5.5-flash-preview` | `LIVE_API` | 4/4 | 100% | 25088 | ¥0.0000 |

## 二、离线流程回归记录 (`DRY_RUN_MOCK` / `SKIPPED_NO_KEY`)

| 厂商 | 模型名称与版本 | 模式 | 通过用例 | 通过率 |
| :--- | :--- | :--- | :--- | :--- |
| `openai` | `gpt-4.1-mini` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `anthropic` | `claude-sonnet-4-20250514` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `volcengine` | `doubao-seed-2-1-lite-260915` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `minimax` | `MiniMax-Text-01` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `xai` | `grok-3-mini` | `SKIPPED_NO_KEY` | 0/4 | 0% |
