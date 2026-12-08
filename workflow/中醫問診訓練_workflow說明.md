# 中醫問診訓練 Workflow 說明

本目錄新增兩支 workflow 範本：

- `中醫問診訓練_出題_workflow.json`
- `中醫問診訓練_評分_workflow.json`

## 對應關係

前端頁面：
- `tcm-training.html`

後端 API：
- `POST /api/tcm-training/start`
- `POST /api/tcm-training/submit`

建議設定檔：

```json
{
  "n8n": {
    "tcmTrainingStartWebhookUrl": "http://127.0.0.1:5678/webhook/tcm-training-start",
    "tcmTrainingSubmitWebhookUrl": "http://127.0.0.1:5678/webhook/tcm-training-submit"
  }
}
```

## 1. 出題 workflow

檔案：
- `中醫問診訓練_出題_workflow.json`

用途：
- 接收醫師姓名與 sessionId
- 從 `public.documents_tcm_sin_ollama` 隨機抽一筆案例
- 只回傳 `年齡資訊 + 問診`
- 保留 `診斷 / 用藥` 為參考答案，不直接顯示在題目

回傳欄位：
- `examId`
- `doctorName`
- `sessionId`
- `caseText`
- `questions`
- `referenceAssessment`
- `referenceMedication`
- `referenceCare`
- `referenceSourceIds`

## 2. 評分 workflow

檔案：
- `中醫問診訓練_評分_workflow.json`

用途：
- 接收使用者三區作答
- 使用 `app.py` 傳入的參考答案，透過 AI rubric 進行評分
- 回傳總分、分項分數、評語與參考答案

回傳欄位：
- `score.total`
- `score.assessment`
- `score.medication`
- `score.care`
- `feedback`
- `modelAnswer`

## 3. 第一版特性

這兩支 workflow 目前是「可先上線串接」版本：

- 出題：可直接使用 PostgreSQL 既有匯入資料
- 評分：已改成 AI rubric，預設呼叫本機 Ollama
- 不影響現有 `tcm-consult.html` 與 `/api/tcm-consult`

## 4. 下一步升級建議

若要再往上升級，建議：

1. 在出題 workflow 中，於 `Pick Random Case` 後插入 LLM 節點
2. 讓 LLM 依案例產生更細的追問與作答提示
3. 若本機不是使用 Ollama，可將評分 workflow 的 HTTP Request 改成其他模型供應商
4. 持續要求 LLM 僅輸出 JSON，格式與目前 `app.py` 相同

建議 rubric：

- 診斷是否抓到主病機
- 是否考慮年齡與症狀重點
- 用藥是否合理且具依據
- 調養建議是否具體可執行
- 是否有危險或不相符的處方方向

## 5. AI 評分注意事項

- 目前評分 workflow 預設呼叫：
  - `http://127.0.0.1:11434/api/generate`
- 預設模型：
  - `qwen3.5:4b`
- 若模型名稱不同，請在 `Build Rubric Prompt` 節點內修改 `ollamaModel`
- 若 AI 偶爾回傳非 JSON，請先調整 prompt，再考慮更換模型
