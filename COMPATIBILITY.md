# 多模型厂商同版本兼容性实测记录 (COMPATIBILITY)

- **评测时间**: `2026-12-18 17:49:55`
- **作品版本**: `v0.4.0-2-g47257cb` (`commit 47257cb`, `dirty=False`)
- **复现命令**: `jlc-dfm eval --mode live`

## 一、真实 API 实测记录 (`LIVE_API`)

| 厂商 | 模型名称与版本 | 状态 | 通过用例 | 通过率 | 单板均值 Token | 估算成本 (元) |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| `google` | `gemini-3.5-flash-lite` | `LIVE_API` | 3/4 | 75% | 17924 | ¥0.0000 |
| `qwen` | `qwen-plus` | `LIVE_API` | 2/4 | 50% | 24197 | ¥0.1936 |
| `zhipu` | `glm-4-flash` | `LIVE_API` | 3/4 | 75% | 12346 | ¥0.0000 |

## 二、离线流程回归记录 (`DRY_RUN_MOCK` / `SKIPPED_NO_KEY`)

| 厂商 | 模型名称与版本 | 模式 | 通过用例 | 通过率 |
| :--- | :--- | :--- | :--- | :--- |
| `openai` | `gpt-4.1-mini` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `anthropic` | `claude-sonnet-4-20250514` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `deepseek` | `deepseek-chat` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `moonshot` | `moonshot-v1-8k` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `volcengine` | `doubao-1-5-pro-32k` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `minimax` | `MiniMax-Text-01` | `SKIPPED_NO_KEY` | 0/4 | 0% |
| `xai` | `grok-3-mini` | `SKIPPED_NO_KEY` | 0/4 | 0% |
