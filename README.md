# GPT-5.6-Luna context window 測試

本資料夾用 Codex OAuth 的 `~/.codex/auth.json` 測試
`gpt-5.6-luna`。腳本只在記憶體中讀取 `access_token` 與 `account_id`，
不會將憑證寫入測試資料或輸出。

## 檔案

- `capture_catalog.py`：擷取本機 Codex 模型 catalog 的非敏感欄位。
- `context_window_probe.py`：以 `access_token` 直接呼叫 Codex Responses 後端。
- `codex_cli_probe.py`：透過 Codex CLI 的 agent identity 流程實測模型。
- `test-data/model-catalog.json`：模型宣告值。
- `test-data/results/<label>/`：每次測試的 prompt、request、原始 response 與摘要。

## 執行

```sh
python3 capture_catalog.py
python3 context_window_probe.py --repeat 1000 --label smoke-1000
python3 codex_cli_probe.py --repeat 1000 --label cli-smoke-1000
python3 codex_cli_probe.py --repeat 300000 --mode needle --label cli-needle-300000
```

腳本使用 `gpt-5.6-luna` 所需的 Responses Lite payload 與
`x-openai-internal-codex-responses-lite: true` header。

`--repeat` 產生重複的 `x ` 字串。它通常接近一個重複單位一個 token，
但判定一律以伺服器回傳的 `usage.input_tokens` 為準。

腳本會以非零狀態碼表示 HTTP 非 200、模型錯誤或傳輸錯誤。

目前的 Codex 後端會對部分新模型要求短效 agent identity。若直接 HTTP
測試回傳 `Model not found`，應以 `codex_cli_probe.py` 完成邊界測試；它仍以
`~/.codex/auth.json` 的 `access_token` 為起點，但由 Codex CLI 執行必要的
身分交換。

`--mode needle` 會把唯一識別字放在 prompt 最前端，並要求模型在讀完填充
資料後回傳該值，用來偵測伺服器是否只是截斷前端內容。
