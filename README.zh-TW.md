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

完整文件（規則表、CI 接法、豁免、SARIF）見英文
[README.md](README.md)。被標記的改動可能是故意的——在 PR 裡
說明即可；沉默才是唯一的破綻。
