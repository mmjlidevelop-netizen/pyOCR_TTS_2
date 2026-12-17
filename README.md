# Win11 截圖 + OCR + 雙引擎 TTS 桌面工具 (`win-ocr-tts`)

一個專為 Windows 11 打造的 Python 桌面小工具，直接呼叫 Windows 11 原生 WinRT API（`Windows.Media.Ocr` 與 `Windows.Media.SpeechSynthesis`），並內建 **Microsoft Edge 線上低延遲神經語音 (`edge-tts`)**，整合全域快捷鍵截圖、多色影像去雜色濾鏡、像素放大鏡吸色、光學字元辨識與極速語音朗讀。

## 功能特色

- **現代化桌面 UI + 系統匣常駐**：可縮小至系統匣背景常駐（右上角另有紅色「關閉」按鈕可直接完全結束程式）；系統匣右鍵選單提供 **暫停快捷鍵 (Pause) / 恢復快捷鍵 (Resume)**；全螢幕或放大視窗時右側設定區維持固定寬度，左側截圖預覽區自動最大化，方便檢視細節與吸色。
- **影像濾鏡與瀏覽器風格分頁預覽**：
  - **檢視排版分頁（Tab）**：以瀏覽器風格分頁管理「上下對比（適合橫向字幕）」、「左右對比」、「僅顯示原始截圖」、「僅顯示處理後截圖」；在「僅顯示原始截圖」或「僅顯示處理後截圖」分頁時，可按 **`Ctrl+Tab`** 快速來回切換。
  - **只保留白色文字（亮度＋低彩度過濾）**：過濾彩色背景與雜訊，僅保留白字並轉為高對比白底黑字送入 OCR。
  - **只保留黑色文字（暗度＋低彩度過濾）**：過濾亮處與深色系彩色雜訊，僅保留黑字／深灰字並輸出為高對比白底黑字送入 OCR。
  - **保留自訂顏色文字（最多 8 色＋吸色放大鏡）**：可同時設定最多 **8 種**保留文字顏色；開啟「點原圖吸色（放大鏡）」後，滑鼠移過原圖會浮現 **10 倍像素級放大鏡與準星**，輕鬆對準中文字細小筆畫連續吸色（右鍵或 `Esc` 結束吸色）；**對已選擇的顏色色塊點擊滑鼠右鍵**，可再次用調色盤修改或直接用吸色工具取代該顏色。
  - **關閉（原圖直接辨識）**：直接使用原始截圖進行 OCR。
- **雙引擎 TTS 語音設定（Edge 線上神經語音 ＋ Windows 11 本機離線語音）**：
  - **Microsoft Edge 線上神經語音 (`edge-tts`，預設)**：採用**背景預連線常駐 WebSocket** 搭配 Windows 11 原生 `msacm32.dll` 逐包即時 MP3 解碼與 `winmm.dll` `waveOut` 零緩衝串流播放（無需 `pygame`），收到首個音訊封包約 `+2 ms` 即開始發聲，大幅縮短首句等待時間；支援記憶體快取即時重播、**暫停／繼續**、**儲存 MP3**，以及內建 **「＋ 新增語音...」語音瀏覽器**（可搜尋／篩選 300+ 種微軟神經語音、試聽並保存至 `%APPDATA%\win-ocr-tts\edge_voices.local.json`）。預設語音為 `zh-CN-XiaoxiaoNeural`。
  - **Windows 11 本機離線語音 (`WinRT`)**：100% 本機離線運作，不需網路連線。兩個引擎各自保存所選語音，並共用調整語速（`0.5x–3.0x`）、音調（`0.5–2.0`）、音量（`0%–100%`）、自動朗讀、新朗讀自動中斷前句、暫停／繼續與試聽測試。
- **免管理員權限全域快捷鍵**（縮小至系統匣時依然有效，皆可在 UI 自訂，亦可於系統匣隨時 Pause / Resume）：
  - `Ctrl+Alt+S`：畫矩形框選截圖 → 濾鏡 → OCR → 以預設語音朗讀
  - `Ctrl+Alt+D`：畫矩形設定【預設截圖區域】（自動保存座標）
  - `Ctrl+Alt+Q`：免框選直接擷取【預設截圖區域】→ 濾鏡 → OCR → 以預設語音朗讀
  - `Ctrl+Alt+X`：立即停止目前朗讀
- **設定檔匯出／匯入**：可在 UI 一鍵匯出目前設定為 `.json`，也可於啟動指令使用 `--config` 參數直接導入先前匯出的設定檔。

---

## 環境需求（Windows 11）

- **Windows 11**（或 Windows 10 1903 以上）
- **Python 3.11 以上**（PyWinRT v4 要求 CPython ≥ 3.11）

---

## 安裝與啟動

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

### 啟動應用程式

```powershell
# 方式 1：直接啟動 GUI（無背景黑窗）
win-ocr-tts

# 方式 2：透過 python 模組啟動（含終端機訊息，方便除錯）
python -m win_ocr_tts

# 方式 3：啟動時導入先前匯出的設定檔 (.json)
python -m win_ocr_tts --config .\my-game-config.json
# 或
win-ocr-tts --config .\my-game-config.json
```

> 使用 `--config <檔案路徑>` 啟動時，程式會讀取該 JSON 設定並套用／保存為目前使用中的設定（不會覆寫你匯出的原始備份檔）。

---

## 詳細教學：在 Windows 11 安裝更多離線語音（TTS）與 OCR 語言包

本程式直接呼叫 Windows 11 內建的 **OneCore 離線語音** 與 **Windows OCR 語言包**。如果下拉選單中語音較少或缺少目標語言，請依照以下步驟安裝：

### 一、安裝更多離線 TTS 語音（兩種方法擇一）

#### 方法 A：透過 Windows 11「設定」圖形介面（最簡單）

1. 按 **`Win + I`** 開啟 Windows **設定**。
2. 左側點選 **「時間與語言」** → 右側點選 **「語音」**。
3. 往下捲動到 **「管理語音」** 區塊，點擊 **「新增語音」**。
4. 在搜尋框輸入想新增的語言並勾選（例如：`中文 (台灣)`、`中文 (香港特別行政區)`、`中文 (中國)`、`日文`、`英文 (美國)`、`英文 (英國)`、`韓文` 等）。
5. 點擊 **「新增」**，等待 Windows 自動下載並安裝完成（通常約數十 MB）。
6. 若需要同時安裝該語言的 OCR 功能，請一併到 **「時間與語言」→「語言與地區」→「新增語言」**，選擇語言後確認勾選 **「文字轉語音」** 與 **「光學字元辨識」** 再點「安裝」。
7. 安裝完成後，回到本程式的 **「TTS 語音設定」** 分頁點擊 **「重新整理」**（無需重開機），即可在「預設語音」下拉選單中看到剛安裝好的新語音。

#### 方法 B：透過系統管理員 PowerShell 指令安裝（快速／批次適用）

1. 按 **`Win + X`** → 選擇 **「終端機 (系統管理員)」**（PowerShell）。
2. 先查詢所有可安裝的離線語音包名稱與目前安裝狀態：
   ```powershell
   Get-WindowsCapability -Online | Where-Object Name -like "Language.TextToSpeech*" | Select-Object Name, State
   ```
3. 依需求執行安裝指令（`State` 為 `NotPresent` 的語系可透過下列指令安裝）：
   ```powershell
   # 繁體中文（台灣）- 例如 Microsoft Hanhan / Yating / Zhiwei
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~zh-TW~0.0.1.0"

   # 繁體中文（香港 / 粵語）- 例如 Microsoft Tracy / Danny
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~zh-HK~0.0.1.0"

   # 簡體中文 - 例如 Microsoft Huihui / Yaoyao / Kangkang
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~zh-CN~0.0.1.0"

   # 日文 - 例如 Microsoft Haruka / Ayumi / Ichiro
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~ja-JP~0.0.1.0"

   # 英文（美國）- 例如 Microsoft Zira / David / Mark
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~en-US~0.0.1.0"

   # 英文（英國）- 例如 Microsoft Hazel / George / Susan
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~en-GB~0.0.1.0"

   # 韓文 - 例如 Microsoft Heami
   Add-WindowsCapability -Online -Name "Language.TextToSpeech~~~ko-KR~0.0.1.0"
   ```
4. 安裝完成後，回到本程式點擊 **「重新整理」** 即可使用新語音。

> **注意事項**：
> - Windows 11「協助工具 → 朗讀程式（Narrator）」中額外下載的 *Natural Voices* 屬於朗讀程式專用模組，微軟並未透過標準 WinRT `Windows.Media.SpeechSynthesis` 介面開放給一般應用程式呼叫；上述「語音 → 新增語音」與 `Language.TextToSpeech` 安裝的 **Windows OneCore 離線語音** 才是本程式可直接列舉與呼叫的語音。

---

### 二、安裝更多 Windows OCR 語言包

若需要辨識特定語言（例如繁體中文、日文、英文），同樣可透過系統管理員 PowerShell 快速安裝：

```powershell
# 查看所有可用的 OCR 語言包
Get-WindowsCapability -Online | Where-Object Name -like "Language.OCR*" | Select-Object Name, State

# 常用 OCR 語言包安裝範例
Add-WindowsCapability -Online -Name "Language.OCR~~~zh-TW~0.0.1.0"
Add-WindowsCapability -Online -Name "Language.OCR~~~zh-CN~0.0.1.0"
Add-WindowsCapability -Online -Name "Language.OCR~~~ja-JP~0.0.1.0"
Add-WindowsCapability -Online -Name "Language.OCR~~~en-US~0.0.1.0"
```

安裝完成後，回到本程式 **「OCR 結果」** 分頁點擊 **「重新整理」** 即可選用。

---

## 設定檔位置與匯出／匯入

- 程式預設自動儲存位置（Windows）：`%APPDATA%\win-ocr-tts\config.json`
- 在主視窗 **「快捷鍵與設定」** 分頁中，可點選 **「匯出目前設定 (Export)...」** 將目前的預設區域、多色濾鏡、TTS 語音與快捷鍵另存為獨立 `.json`（例如針對不同遊戲或軟體各自備份一份設定），日後可從 UI **「匯入設定檔 (Import)...」** 或透過 `python -m win_ocr_tts --config xxx.json` 直接導入。

## 開發與測試

```bash
pip install -e ".[dev]"
pytest -v
```
