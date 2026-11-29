# LINE 群組點餐機器人（FastAPI + Google Sheets）

放在 LINE 群組中協助大家快速點餐、自動統計品項數量與點餐人員，並同步記錄到 Google 試算表的 LINE Bot。

---

## 功能一覽

| 指令 / 觸發方式 | 說明 | 範例 |
| --- | --- | --- |
| `*餐點名稱` | 新增點餐（`*` 後有無空白皆可），每次新增即回覆目前統計與已點餐人員名單 | `*雞腿飯`、`* 雞腿飯` |
| `*餐點名稱 x數量` / `*餐點*數量` | 單筆指定多份數量 | `*紅茶 x2`、`*紅茶*2` |
| 多行 `*餐點` | 單則訊息可換行一次點多樣 | `*雞腿飯`（換行）`*紅茶 x2` |
| `*取消 餐點名稱 [x數量]` | 僅刪除**發訊者自己**點的該品項（預設刪 1 份，避免誤刪他人餐點） | `*取消 紅茶`、`*取消 紅茶 x2` |
| `-----`（5 個以上連續 `-`） | 終止本輪計入並輸出最終統計總表，同時保留後續選擇接續或重製 | `-----`、`-------` |
| `*接續`（或 `*繼續`） | 重新開啟已終止的點單，保留舊紀錄並自動補登暫存餐點 | `*接續` |
| `*重製`（或 `*重置`） | 清空該群組所有點餐紀錄並重新開啟點單 | `*重製` |
| `*說明`（或 `*指令`） | 顯示使用說明 | `*說明` |

### 特別機制說明
1. **群組隔離**：不同 LINE 群組、多人聊天室與個人視窗各自獨立計算，不會互相混用。
2. **已點餐人員單獨列出**：每次回覆與最終總表皆會單獨列出 `👥 已點餐人員（共 N 人）`，Google 試算表內亦會自動建立並同步 `ordered_users` 分頁。
3. **終止後再點餐不遺失**：輸入 `-----` 終止收單後，若群組內還有人輸入 `*餐點`，機器人會先**暫存**該筆餐點，並跳出快速回覆按鈕讓大家選擇：
   - **接續上次點單**（`*接續`）：保留舊點單並自動補登剛剛那筆餐點
   - **重製並計入新點餐**（`*重製並計入`）：清空舊點單後自動補登剛剛那筆餐點
   - **全部清空（不計入）**（`*重製`）：全部歸零重新開始

---

## 一、LINE Developers 設定教學（取得 Token 與 Secret）

1. 前往 [LINE Developers Console](https://developers.line.biz/console/) 並登入 LINE 帳號。
2. 建立或選擇一個 **Provider**，接著點選 **Create a new channel** → 選擇 **Messaging API**。
3. 填寫機器人名稱、說明、類別等基本資料後建立 Channel。
4. 在 Channel 的 **Basic settings** 分頁下方找到 **Channel secret**，複製保存。
5. 切換到 **Messaging API** 分頁：
   - 拉到最下方找到 **Channel access token (long-lived)**，點選 **Issue** 產生並複製保存。
   - 開啟 **Use webhook**（稍後取得網址後再填入 Webhook URL）。
6. 點選頁面中 **LINE Official Account Manager** 的連結（或前往 [manager.line.biz](https://manager.line.biz/)）：
   - 進入「設定」→「聊天」→ **加入群組或多人聊天室**：設為 **接受**（這樣才能把機器人拉進 LINE 群組）。
   - 進入「設定」→「回應設定」→ 關閉「自動回應訊息」與「加入好友的歡迎訊息」（避免跟程式重複回話）。

---

## 二、Google Sheets 試算表與服務帳號設定教學

1. 前往 [Google Cloud Console](https://console.cloud.google.com/)，建立一個新專案（或使用現有專案）。
2. 在左側選單「API 和服務」→「程式庫」，分別搜尋並 **啟用**：
   - **Google Sheets API**
   - **Google Drive API**
3. 前往「API 和服務」→「憑證」→ 點選上方 **建立憑證** → **服務帳號（Service Account）**：
   - 輸入名稱（例如 `line-order-bot`）後建立並完成。
4. 點進剛剛建立的服務帳號 → 切換到 **金鑰（Keys）** 分頁 → **新增金鑰** → **建立新金鑰** → 選擇 **JSON** 下載。
   - 將下載的 JSON 檔案改名為 `credentials.json` 並放到專案根目錄（請勿上傳到 GitHub）。
   - 打開這個 JSON 檔，記下其中的 `"client_email"`（格式類似 `line-order-bot@xxx.iam.gserviceaccount.com`）。
5. 前往 [Google 試算表](https://sheets.google.com/) 新增一個空白試算表：
   - 點擊右上角 **共用**，把剛剛複製的 `client_email` 加入共用對象，權限設為 **編輯者（Editor）**。
   - 從瀏覽器網址列取得試算表 ID（`https://docs.google.com/spreadsheets/d/` **這一段就是 GOOGLE_SHEET_ID** `/edit`）。
6. 機器人啟動並收到訊息後，會自動在該試算表中建立並維護 4 個分頁：
   - `orders`：每位成員的逐項點餐明細
   - `sessions`：各群組目前是開啟（`open`）或已終止（`closed`）與暫存資料
   - `ordered_users`：**獨立列出的已點餐人員名單與每人總份數**
   - `summary`：依品項合併的數量與點餐人員總表

---

## 三、本機啟動與測試（搭配 ngrok）

### 1. 安裝套件與設定環境變數

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

編輯 `.env` 填入你的設定：

```env
LINE_CHANNEL_SECRET=你的_channel_secret
LINE_CHANNEL_ACCESS_TOKEN=你的_channel_access_token
STORAGE_BACKEND=gsheets
GOOGLE_SHEET_ID=你的試算表_ID
GOOGLE_CREDENTIALS_FILE=credentials.json
```

> 若想先不連 Google Sheets、單純在記憶體測試指令，可暫時將 `STORAGE_BACKEND` 改為 `memory`。

### 2. 啟動本機伺服器

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 3. 使用 ngrok 取得公開 HTTPS 網址

1. 下載並登入 [ngrok](https://ngrok.com/)。
2. 執行：
   ```powershell
   ngrok http 8000
   ```
3. 複製 ngrok 產生的 `https://xxxx.ngrok-free.app` 網址。
4. 回到 LINE Developers Console → **Messaging API** → **Webhook URL** 填入：
   ```text
   https://xxxx.ngrok-free.app/callback
   ```
5. 點擊 **Verify** 出現 `Success`，並確認 **Use webhook** 已開啟，即可把機器人邀請進 LINE 群組測試！

---

## 四、免費雲端部署建議（Render / Zeabur）

本專案使用標準 FastAPI，可直接部署到 **Render** 或 **Zeabur**：

1. 將專案推送到 GitHub（`.gitignore` 已排除 `.env` 與 `credentials.json`，請確認不要把金鑰推上去）。
2. 在雲端平台建立 Web Service：
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
3. 在雲端平台的 **Environment Variables** 設定：
   - `LINE_CHANNEL_SECRET`
   - `LINE_CHANNEL_ACCESS_TOKEN`
   - `STORAGE_BACKEND=gsheets`
   - `GOOGLE_SHEET_ID`
   - `GOOGLE_CREDENTIALS_JSON`：直接貼上 `credentials.json` 檔案的**完整內容**（雲端上不需放檔案）
4. 部署完成後，將 LINE Developers 的 **Webhook URL** 改成 `https://你的網域/callback` 並按下 Verify。

---

## 五、執行自動化測試

```powershell
pytest -v
```
# bot
