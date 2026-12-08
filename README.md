# 對話摘要（最新）

## 目標
建立三個可串接 n8n webhook 的查詢頁面，並持續優化成可實際展示與操作的多頁面介面。

## 目前頁面與定位
- `index.html`：IVF預約統計查詢(2022年)
- `tcm-consult.html`：中醫診斷用藥建議(醫師使用)
- `tcm-training.html`：中醫問診訓練評分
- `hr-qa.html`：人資辦法Q/A

## 已完成功能
1. 三頁切換與共通 UI
- 每頁上方有 `n8n 測試 網頁 title`
- 三個按鈕可切換頁面
- 查詢按鈕文字統一為「查詢」

2. webhook 串接
- 每頁以 `POST` 傳送 JSON 到各自 webhook
- request body 包含：`question`、`sessionId`、`sentAt`
- 支援回應格式：`{ "success": true/false, "reply": "..." }`

3. Session 機制
- 每個功能獨立 session（localStorage key 不同）
  - IVF：`n8n_session_ivf_2022`
  - 中醫：`n8n_session_tcm_consult`
  - 人資：`n8n_session_hr_qa`

4. 回答顯示方式
- 問答以對話氣泡顯示並持續 append
- 回答區固定高度、可捲動（避免頁面無限拉長）
- 中醫頁右側查詢紀錄可點選，點選後會回填左側問題並顯示中央回答內容

5. 版面配置
- 中醫頁桌機寬度：`90vw`
- 中醫頁三欄比例：`30% / 50% / 20%`
- 手機 RWD（`max-width: 900px`）滿版
  - `body` 無留白
  - `.card` 使用 `100vw`，並移除左右邊框與圓角

6. 文案調整
- 中醫頁標題改為：`中醫診斷用藥建議(醫師使用)`
- 中醫頁欄位「你的問題」改為「客人診狀」

7. 正式 webhook URL 對應
- 人資：`http://localhost:5678/webhook/bc8b8b7a-34cd-49d0-9519-825a141a3c76`
- IVF：`http://localhost:5678/webhook/dcafced2-af3e-4c8a-bf9f-857646cde22c`
- 中醫：`http://localhost:5678/webhook/07d6d928-54fe-49d8-bec5-df537fff43c2`

8. 預設範例資料（開頁即顯示）
- IVF 頁：
  - 問題：`請統計2022年30歲以上的預約人數`
  - 回答：`2022年30歲以上的預約人數為360人。`
- 中醫頁：
  - 問題：`34歲，女性，不孕三年，無IVF經驗`
  - 回答：已預設完整長文範例（含調理項目與追問）
- 人資頁：
  - 問題：`公司績效制度`
  - 回答：已預設完整長文範例（含制度重點條列）

9. 中醫頁 PostgreSQL 紀錄功能
- `tcm-consult.html` 目前改由本地 `app.py` 處理
- `app.py` 會：
  - 呼叫中醫 n8n webhook 取得回答
  - 直接寫入 PostgreSQL `tcm_consult_logs`
  - 讀取指定醫師最近 10 筆問答紀錄
- 紀錄欄位包含：
  - `doctor_name`
  - `question`
  - `reply`
  - `execution_seconds`
  - `asked_at`
- 右側查詢紀錄顯示指定醫師最近 10 筆問答資料

10. 中醫頁本次優化
- 查詢按鈕右方新增 n8n 執行秒數顯示
- 中央回答區固定為三個區塊呈現：
  - `診斷建議（Assessment／評估）`
  - `用藥方案建議（Plan／計畫）`
  - `調養方案建議（Plan／計畫）`
- n8n 回覆若使用 Markdown 標題格式，例如：
  - `### 診斷建議（Assessment／評估）`
  - `### 用藥方案建議（Plan／計畫）`
  - `### 調養方案建議（Plan／計畫）`
  會自動解析並顯示到對應中央區塊
- 若回覆未明確分段，前端會以段落與關鍵字做 fallback 分類
- 點選右側歷史紀錄時，會同步顯示：
  - 左側問診資訊
  - 中央三個回答區塊的對應內容
  - 該筆執行秒數

11. 2026-06-21 文案更新
- `tcm-consult.html` 左側輸入欄標籤由 `請輸入 問診資訊` 改為 `請輸入 問診資訊(S/O)`
- `tcm-consult.html` 中央欄標題由 `AI 資料庫RAG查詢(A/P)` 調整為 `AI 資料庫RAG查詢`

12. 2026-06-22 中醫頁顯示規則更新
- 中醫頁中央欄不再顯示單一整段回覆，而是固定顯示三個結果卡片
- 右側歷史紀錄點選後，會套用與最新查詢結果相同的解析規則
- 已支援依下列標題格式對應顯示：
  - `### 診斷建議（Assessment／評估）`
  - `### 用藥方案建議（Plan／計畫）`
  - `### 調養方案建議（Plan／計畫）`

13. 2026-06-22 Git 版本控制與遠端倉庫建立
- 在 `n8nwebhome` 目錄初始化新的 git repository，分支為 `main`
- 新增 `.gitignore`，排除：
  - `__pycache__/`
  - `*.pyc`
- 建立首次 commit：
  - `chore: initialize n8n web home project`
- 建立 GitHub 遠端倉庫：
  - `https://github.com/gistshu/n8nwebhome`
- 已成功將本地 `main` push 到 `origin/main`

14. 2026-06-23 中醫頁版面、來源編號與錯誤處理更新
- `tcm-consult.html` 頁面背景 `card` 改為滿版顯示，移除外圍留白
- `content-grid` 調整為吃滿整個 `card` 高度
- 中醫頁桌機三欄比例調整為：
  - 左欄 `20%`
  - 中欄 `60%`
  - 右欄 `20%`
- `請輸入 問診資訊(S/O)` 區塊高度調整為約佔左欄 `40%`
- `AI 資料庫RAG查詢` 區塊保留在中間欄位顯示
- `用藥方案建議（Plan／計畫）` 會自動移除 n8n 回傳文字中的 `藥品／方劑：` 或 `藥品/方劑:`
- 中醫頁來源編號改為可點擊按鈕，例如 `1991`、`11887`
- 點擊來源編號後會跳出 modal 視窗，並透過 `app.py` 查詢 PostgreSQL：
  - 資料表：`public.documents_tcm_sin_ollama`
  - 對應欄位：`id`
  - 顯示內容：`text`
- `app.py` 新增 `/api/tcm-consult/source?sourceId=...` API 供前端查詢來源內容
- 中醫頁初始化顯示規則更新：
  - 若該醫師已有查詢紀錄，開頁後會自動使用查詢紀錄第一筆作為預設顯示
  - 包含左側問診文字、中央回覆內容、執行秒數與右側第一筆高亮
  - 若無紀錄，才退回原本寫死的範例資料
- 若 n8n webhook 未開啟而回傳 `404`：
  - 前端 `status` 位置顯示紅字：`後端AI模型尚未啟動，請洽資訊部`
  - 不將此筆查詢寫入 `tcm_consult_logs`
  - 不把這句訊息顯示到中間回覆區塊

15. 2026-07-08 中醫頁回覆解析與來源編號修正
- 修正 `tcm-consult.html` 中央三區塊解析規則
  - 改為以逐行標題判斷 `診斷建議`、`用藥方案建議`、`調養方案建議`
  - 避免 `診斷建議` 區塊錯誤吞入後續 `用藥方案建議` 與 `調養方案建議` 內容
- 新增診斷區標題別名支援：
  - `### 處方建議（評估）`
  - `### 處方建議`
- 修正來源編號按鈕轉換規則
  - 前端只會將方括號格式的來源編號，例如 `[3567]`、`[1112]` 轉為可點擊按鈕
  - 避免將相似度數值如 `0.6416` 中的 `6416` 誤判為來源編號

16. 2026-07-08 新增中醫問診訓練評分骨架，且不影響既有中醫查詢功能
- 保留原本 `tcm-consult.html` 與 `/api/tcm-consult` 流程，不覆蓋既有中醫診斷用藥建議功能
- 新增獨立頁面：
  - `tcm-training.html`
- 新增獨立 API：
  - `POST /api/tcm-training/start`
  - `POST /api/tcm-training/submit`
  - `GET /api/tcm-training/history?doctorName=...`
- `app.py` 新增訓練資料表：
  - `tcm_training_exam_sessions`
  - `tcm_training_attempts`
- 訓練頁支援：
  - 依已匯入 PostgreSQL / PGVector 資料隨機產生案例題目
  - 使用者輸入 `診斷 / 用藥 / 調養` 三區作答
  - 送出後顯示分數、評語、參考答案與最近評分紀錄
- 訓練頁目前改為嚴格模式：
  - 若 `app-config.json` 尚未設定訓練用 webhook URL，前端會直接顯示錯誤
  - 若對應的 n8n workflow 未啟動或回傳格式錯誤，前端不再使用本地 fallback 題目與評分
- 已新增 workflow 範本檔：
  - `workflow/中醫問診訓練_出題_workflow.json`
  - `workflow/中醫問診訓練_評分_workflow.json`
  - `workflow/中醫問診訓練_workflow說明.md`
- 改為使用設定檔：
  - `app-config.json`
- 題目顯示規則已避免直接洩漏匯入資料中的 `診斷` 與 `用藥` 內容：
  - 前端題目只顯示案例問診與年齡資訊
  - 參考答案保留在後端供評分使用

17. 2026-07-08 中醫問診訓練流程、首頁與 AI rubric 持續完善
- 新增主頁：
  - `index.html`
  - 畫面置中，中央上方為標題，下方提供兩個按鈕連往：
    - `tcm-consult.html`
    - `tcm-training.html`
- `tcm-training.html` 題目與評分顯示優化：
  - 評分結果卡片新增各區塊總分顯示：
    - `診斷 40 分`
    - `用藥 40 分`
    - `調養 20 分`
    - `總分 100 分`
  - 評分區旁新增 `評分邏輯` hint，可跳出 modal 說明評分方式
  - 案例內容右上方顯示來源編號，點擊後可跳出 modal 檢視資料庫原始案例內容
  - 評語改為分區顯示，並對關鍵字加入粗體與色彩 highlight，方便辨識重點建議
- 訓練評分已改為 AI rubric：
  - n8n `中醫問診訓練_評分_workflow.json` 會呼叫本機 Ollama 進行 rubric 評分
  - 目前預設模型為 `qwen3.5:4b`
  - rubric 會輸出：
    - `score`
    - `feedback`
    - `modelAnswer`
- AI rubric workflow 修正紀錄：
  - 修正 `Call Ollama Rubric` JSON body 語法錯誤
  - 因本機無 `qwen3:latest`，改用實際存在的 `qwen3.5:4b`
  - 因 Ollama 有時將內容放在 `thinking` 而非 `response`，已擴充 `Normalize AI Rubric Result` 的解析邏輯
  - 解析節點目前會兼容不同欄位命名，並在缺少必要欄位時明確報錯
- 訓練出題 workflow 修正紀錄：
  - `Build Exam Payload` 不再使用受限的 `crypto` 模組
  - 改用前端可接受且 PostgreSQL `uuid` 欄位可寫入的 UUID 格式 `examId`
- 訓練模式改為完全依賴 workflow：
  - 若 `中醫問診訓練_出題` 或 `中醫問診訓練_評分` workflow 未啟動，前端會直接報錯
  - 不再使用本地 fallback 題目與 fallback 評分，避免看似正常但實際未走 n8n
- 設定方式調整：
  - n8n URL 不再透過環境變數設定
  - 統一由 `app-config.json` 管理：
    - `n8n.tcmConsultWebhookUrl`
    - `n8n.tcmTrainingStartWebhookUrl`
    - `n8n.tcmTrainingSubmitWebhookUrl`
- 訓練結果資料儲存位置：
  - 題目 session 儲存在 PostgreSQL `tcm_training_exam_sessions`
  - 評分結果儲存在 PostgreSQL `tcm_training_attempts`
  - 包含分數、評語 JSON、參考答案、作答內容與時間

18. 2026-12-07 中醫病例庫重新匯入與 RAG 流程改版
- 開發範圍：目前只開發 `tcm-consult.html` 與 `tcm-training.html`，HR 與 IVF 暫停開發
- 病患隱私：`datas/`（醫令資料、轉檔結果、資料庫備份）已加入 `.gitignore`，不可進版控
- 轉檔工具（`tools/`）：
  - `csv_group_to_json.py`：醫令 CSV 依就診分組轉 JSON，同一檔內同病患、同診斷（`labdt`）只留最新一次就診
    - `mbirthdt`（生日）改為選填，缺少時年齡留空
    - 放寬欄位長度上限，避免超長問診內容造成中斷
    - 新增 `--exclude-kdt`，可排除指定的異常資料
  - `json_group_to_csv.py`：JSON 轉成 n8n 匯入用的 `_v.csv`
    - 改為不寫 BOM；舊資料的 `日期` 全部空白，研判是 BOM 讓 n8n 讀不到第一欄 `date`
  - 年齡由 `csv_group_to_json.py` 以 `date` 與 `mbirthdt` 計算，n8n 只解析 `input` 第一行的年齡文字
  - 轉檔指令（兩家診所各執行一次）：
    ```bash
    python3 tools/csv_group_to_json.py datas/<來源檔名>.csv -o datas/<來源檔名>.json
    python3 tools/json_group_to_csv.py datas/<來源檔名>.json -o datas/<來源檔名>_v.csv
    ```
- 資料庫重新匯入（`documents_tcm_sin_ollama`）：
  - 舊資料 16,376 筆有重複且日期空白，已備份後清空
    - 備份：`datas/backup/<備份檔名>.dump`
  - 新資料來源：A 診所、B 診所 2021-2026，轉出 26,753 筆，扣除缺診斷或問診者，預期匯入 22,814 筆
  - 匯入結果：已完成，共 **22,813 筆**（A 診所 13,515、B 診所 9,298），`document_id`、日期、向量齊全，無重複匯入；81 筆因原始資料無生日而缺年齡
  - 匯入過程：約 6 小時；B 診所一筆 4,950 字的問診超過 embedding 模型上限，使同批 100 筆被略過，其中 99 筆已補匯，超長那筆捨棄
  - 匯入方式：`_v.csv` 放在 `/Users/shushu/.n8n-files/dataset/`，由 n8n `中醫資料匯入_PGVector_保留年齡text版` 匯入
  - n8n 只新增、不檢查重複，中斷後不可直接重跑；也會讀取資料夾內所有檔案，匯入前只留這次要匯入的檔案
  - 清空時未重設 `id`，新資料從 20741 開始；舊問診紀錄的來源編號已無法開啟
- RAG 流程改版：新增 `workflow/中醫教學QA_RAG_v2.json`，保留舊版 `中醫教學QA_RAG_16sec.json`
  - 起因：現行格式的 57 筆問診紀錄中，48 筆（84%）是程式保底範本，AI 回答沒被採用，當時研判是 `num_predict: 320` 太短被截斷（2026-12-08 查明另有原因，見第 19 節）
  - `num_predict` 調為 1000、`num_ctx` 調為 8192；缺哪段只補哪段，不再丟棄整份回答
  - 案例問診（前 400 字）送入 AI，比對症狀與舌脈
  - 來源只保留本次案例的編號，沒有則標「未標示來源」
  - 用藥由程式照病歷按案例分列，不經過 AI
  - 單一命中只用第 1 名；多案例須達相似度門檻
  - 節點程式已用 40 組真實病例的檢索結果測試通過；搭配 AI 模型的實測見第 19 節
- 待辦（2026-12-08 更新）：
  - [x] n8n 匯入完成，已檢查筆數、年齡與日期
  - [x] 已補上 `document_id`；日後每次匯入後都要再執行，否則來源編號無法點開：
    ```sql
    UPDATE public.documents_tcm_sin_ollama
    SET metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object('document_id', id::text)
    WHERE COALESCE(metadata->>'document_id', '') = '';
    ```
  - [x] 已移走 `/Users/shushu/.n8n-files/dataset/` 的補匯檔
  - [x] 已在 n8n 匯入並啟用 v2，修正後以 4 題測試（與舊版共用 `tcm-teaching-rag` 路徑，不可同時啟用）
    - 看 `格式化 LLM 回覆` 輸出的 `fallbackSections`，若含 `assessment` 表示 AI 評估未被採用
  - [x] `app-config.json` 已改為正式網址 `/webhook/`
  - [ ] RAG 其餘改善：相似度門檻重新校正、沒有分數時不自編相似度、醫囑分類與小數點修正、Ollama 錯誤處理、衛教資料（抽查時僅 0.8% 病例有醫囑）

19. 2026-12-08 中醫頁用藥分組、案例比較與 RAG v2 修正
- RAG v2 修正（`workflow/中醫教學QA_RAG_v2.json`，修改後需重新匯入 n8n）：
  - 問題：AI 有作答，但畫面一直顯示保底內容
  - 原因：HTTP 節點用「Raw 內文＋JSON 回應」時，n8n 2.8.4 會改用串流且不讀取內容；改為 JSON 內文後正常
  - 舊版 `中醫教學QA_RAG_16sec.json` 有同樣設定且未修正，另有用藥最多 12 行的限制，不建議再使用
  - 防止 AI 編造：AI 只能引用「案例 N」，由程式換回病歷編號；引用不存在的案例或編造的調養建議會被捨棄
  - `temperature` 改為 0；以鼻炎、寒咳、熱咳、失眠 4 題測試，評估都採用 AI 回答，作答約 13～17 秒
- 診斷建議：
  - 第一行顯示「診斷結果」，由程式統計參考案例病歷上的診斷，不經過 AI
  - 新增「案例比較」頁籤，並列各案例的相符症狀、問診差異、舌脈與用藥原因
    - 點開頁籤才由 `app.py` 直接呼叫本機 Ollama（預設 `qwen3.5:4b`），每個案例約 10 秒
    - 症狀文字取自病歷原文；挑選、配對與藥品功效由 AI 產生，可能有誤
- 用藥方案建議：
  - 改為表格：用藥、劑量、頻率、案例編號；同一種藥合併，劑量或頻率不同時分列
  - 頻率沒有記錄就留白；劑量是病歷登錄值，可能是整次處方的總量
  - 分為三組：關鍵用藥（對應多項症狀）、輔助用藥（對應一項）、其他用藥（預設收合）
  - 分組依全部病歷統計，不經過 AI：有該症狀的病歷中，此藥使用率達整體 2 倍以上、至少 10 例
  - 認不出症狀，或用藥都與症狀無明顯關聯時，不分組並列出全部用藥
- `app.py` 新增 API：
  - `POST /api/tcm-consult/case-summary`：案例比較
  - `POST /api/tcm-consult/drug-relevance`：用藥與症狀的統計關聯
  - 病歷統計存在記憶體，重新匯入病歷後要重啟 `app.py`
  - 可在 `app-config.json` 用 `ollama.baseUrl`、`ollama.model` 更換案例比較的模型（不影響 n8n）
- 已知限制：
  - AI 評估仍可能與病歷不符，需由醫師核對
  - 用藥分組只代表常一起出現，不代表療效，也未考慮寒熱虛實（例如虛寒案例仍會列出麻杏甘石湯）
  - 症狀詞庫只有 49 種（`app.py` 的 `SYMPTOM_PATTERNS`）
- 待辦：
  - [ ] 擴充症狀詞庫，請醫師確認
  - [x] 補上參考案例沒用到的方劑（改以適應症比對，見第 20 節）
  - [ ] 標示藥品寒熱屬性，對照表需由醫師確認
  - [ ] 比較較大的 AI 模型，改善評估正確性

20. 2026-12-08 納入中藥參考資料
- 來源（共 678 筆，存於 PostgreSQL `tcm_drug_reference`）：
  - 衛福部「中藥基準方」200 方：https://www.cmthp.mohw.gov.tw/Home/Prescription?pid=1
  - 臺北市立聯合醫院「中藥電子處方集」478 筆（同名藥只取一筆）：https://websrv01.tpech.gov.tw/CMWP
- 匯入：`python3 tools/import_tcm_reference.py`（`--refresh` 重新下載，約 25 分鐘），匯入後重啟 `app.py`
  - 下載內容存於 `datas/`，不進版控；資料版權屬原機關
- 用藥方案建議：
  - 藥名下方顯示效用，點開可看性味歸經、適應症、注意事項與來源；注意事項提到孕婦時以紅字提醒
  - 適應症符合兩項以上症狀的藥，從「其他用藥」移到「輔助用藥」
  - 新增「補充參考方劑」：適應症符合兩項以上症狀、但參考案例沒用到的方劑，最多 5 個
  - 全部由程式比對，不經過 AI；n8n 流程不變
- 已知限制：
  - 約 83% 的病歷用藥紀錄可對應；自費複方，以及 `平胃散B` 這類可能組成不同的藥不比對
  - 藥名對照在 `app.py` 的 `DRUG_ALIASES`，適應症寫法在 `REFERENCE_PATTERNS`，需由醫師確認
  - 只比對文字，未辨寒熱虛實；未列注意事項不代表安全
  - 衛福部網站「大建中湯」的適應症與「木防己湯」幾乎相同，疑似原站誤植，目前照原文保留

## 啟動方式
- 啟動本地整合服務：
  - `python3 app.py`
- 開啟：
  - `http://127.0.0.1:8000/`
  - `http://127.0.0.1:8000/tcm-consult.html`
  - `http://127.0.0.1:8000/tcm-training.html`

## 使用範圍與安全注意事項
- 本專案為開放式專案，目前只在本機（`127.0.0.1`）執行，沒有登入機制
- `app.py` 會將整個專案資料夾當成網頁內容提供，包含 `datas/`；該資料夾若有病歷，連得到服務的人都能下載
- 若要透過 ngrok 等工具對外開放（例如 `https://example.ngrok-free.app/tcm-consult.html`，此為假網址），請自行加上登入、限制可存取的檔案，並保護病歷資料
- 下載使用者需自行負責資料安全與保護

## PostgreSQL
- 預設連線字串：`dbname=postgres user=shushu`
- 可用環境變數覆蓋：
  - `PG_DSN`
  - `APP_HOST`
  - `APP_PORT`

## 設定檔
- `app.py` 會讀取專案根目錄的 `app-config.json`
- 目前 n8n 相關 URL 改由此檔設定：
  - `n8n.tcmConsultWebhookUrl`
  - `n8n.tcmTrainingStartWebhookUrl`
  - `n8n.tcmTrainingSubmitWebhookUrl`

## 相關摘要檔
- `conversation-summary.md`：本檔（已更新）
- `conversation-summary.html`：先前由 md 轉出的 HTML 版本
