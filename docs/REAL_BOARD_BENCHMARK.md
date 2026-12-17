# 真实开源多层板 DFM 压测报告 (`REAL_BOARD_BENCHMARK`)

使用官方 `kicad-to-easyeda-eprj3` 将本地 KiCad 10 Demo 与 GitHub 开源 4/6 层硬件工程转换为 `.eprj3` 后，经 `lceda-pro format validate` 校验并运行 `jlc-dfm scan` 与 `jlc-dfm fix` 的实测结果：

| 工程来源 | 铜箔层 | 尺寸 (mm) | 器件/走线/过孔 | `format validate` | 修复前 DFM | 修复后 DFM | 修复/死锁动作 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| KiCad10: StickHub | 2L (`jlc_2layer_standard`) | 16.5×40.0 | 94/1113/87 | PASS | FAIL (6) | FAIL (6) | FIXED=0, DEADLOCK=0 |
| KiCad10: RoyalBlue54L-Feather | 6L (`jlc_6layer_precision`) | 58.42×22.86 | 71/865/183 | PASS | FAIL (366) | PASS | FIXED=183, DEADLOCK=0 |
| KiCad10: CM5 Minima | 6L (`jlc_6layer_precision`) | 61.199×64.2 | 112/1884/444 | PASS | PASS | PASS | FIXED=0, DEADLOCK=0 |
| OpenSource 6L: Protocentral Pulse v4 | 6L (`jlc_6layer_precision`) | 29.708×16.39 | 16/73/9 | PASS | PASS | PASS | FIXED=0, DEADLOCK=0 |
