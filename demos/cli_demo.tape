# VHS script to record a crisp 1080p CLI demo for JLC-DFM-Agent
Output demos/jlc_dfm_demo.mp4
Output demos/jlc_dfm_demo.gif

Set Shell "pwsh"
Set FontSize 18
Set Width 1600
Set Height 900
Set Theme "Catppuccin Mocha"

Type "jlc-dfm doctor"
Enter
Sleep 2s

Type "jlc-dfm scan examples/02_case1_fixable"
Enter
Sleep 2.5s

Type "jlc-dfm fix examples/02_case1_fixable --verify-native --visual-diff -o outputs/demo_case1"
Enter
Sleep 5s

Type "jlc-dfm agent examples/04_case3_deadlock_upgrade --vendor mock --model mock-react-v1"
Enter
Sleep 2.5s
