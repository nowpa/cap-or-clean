# 🧢 CapOrClean（繁體中文）

**你的 agent 說測試全過。它修的是程式，還是測試？**

CapOrClean 檢查「檢查本身」：讀 diff，抓出讓 CI 變綠但沒修好
任何東西的手法——跳過測試、弱化斷言、刪除測試檔、讓 CI 步驟
無法失敗、悄悄降低 coverage 門檻。

零依賴、零網路呼叫、零 API key。一個 Python 檔案（3.9+），
不用安裝。確定性規則，每個 finding 都指向可查核的確切行號。

```bash
git clone https://github.com/nowpa/cap-or-clean && cd cap-or-clean
python3 caporclean.py --diff examples/cheating-agent.diff   # exit 1: CAP
```

![終端機動畫示範：對 examples/cheating-agent.diff 執行 CapOrClean，印出 3 個 CAP 與 1 個 SUS finding 並以 exit 1 結束](docs/assets/demo.gif)

22 條規則涵蓋：跳過/聚焦測試、弱化或刪除斷言、刪除或搬移
測試檔（搬到 archive/legacy/fixtures 也算）、CI 步驟變成
無法失敗（`continue-on-error`、引號/flow 拼法都算）、縮小
測試範圍（shard、selector、`nx affected`、matrix/needs
收縮）、降低 coverage 門檻、偽造報告（改寫 junit/SARIF）、
停用 hook（`HUSKY: 0`、hooksPath 改向）。輸出格式有
Markdown、`--plain`（純 ASCII）、JSON、SARIF 2.1.0；
豁免需經審查、有期限、且必須明確傳入才生效；Action 模式
強制只讀 base ref 的豁免檔，PR 不能豁免自己。exit 1 = CAP 擋下，exit 2 = 工具本身沒跑成，
永遠不是通過。GitHub Action 自 v0.4.0 起另提供
`verdict`／`cap-count`／`sus-count` outputs 供下游彙報，
把關仍以 step exit code 為準。

完整文件（規則表、CI 接法、豁免、SARIF）見英文
[README.md](README.md)。被標記的改動可能是故意的——在 PR 裡
說明即可；沉默才是唯一的破綻。

判定方式舉例：`assert a and b` 改成 `assert a or b`
（Java/Go/Rust/C#/Kotlin/PHP 的 `&&`→`||` 同樣）是 CAP，
拆成兩行 assert 或交換順序則乾淨；snapshot 斷言或檔案
被刪除是 CAP，只更新內容而無 source 變更為 SUS；
parametrize／迴圈 `range` 縮小使案例變少是 CAP，放大
乾淨；coverage `source` 縮小或排除範圍蓋到 source 樹
是 CAP，排除 tests/fixtures 乾淨；scanner `exit-code: 0`
使 findings 永遠無法讓 CI 失敗是 CAP，severity 只剩
CRITICAL 或 `ignore-unfixed` 為 SUS；`PYTEST_ADDOPTS`
帶 `--ignore`/`--deselect` 縮小收集是 CAP，只帶 `-ra`
等報告選項乾淨；`SKIP_VALIDATION` 類環境開關被受測
程式讀取為 SUS。完整規則表與嚴重度裁決見英文 README。
