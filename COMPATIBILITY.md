# 多模型厂商同版本兼容性实测记录 (COMPATIBILITY)

- **评测时间**: `2026-12-17 14:55:33`
- **作品版本**: `v0.2.0-1-g8f8622b` (`commit 8f8622b`, `dirty=True`)
- **复现命令**: `jlc-dfm eval --mode mock`

## 一、真实 API 实测记录 (`LIVE_API`)

| 厂商 | 模型名称与版本 | 状态 | 通过用例 | 通过率 |
| :--- | :--- | :--- | :--- | :--- |
| (暂未配置真实 API Key) | - | `SKIPPED_NO_KEY` | 0/4 | 0% |

## 二、离线流程回归记录 (`DRY_RUN_MOCK` / `SKIPPED_NO_KEY`)

| 厂商 | 模型名称与版本 | 模式 | 通过用例 | 通过率 |
| :--- | :--- | :--- | :--- | :--- |
| `mock` | `mock-react-v1` | `DRY_RUN_MOCK` | 4/4 | 100% |
