# GPT-5.6-Luna context window 實測報告

測試日期：2026-07-13

測試環境：macOS、Codex CLI 0.144.1、ChatGPT OAuth、
`https://chatgpt.com/backend-api/codex/responses`

* * *

## 結論

**本次實測不支持 `gpt-5.6-luna` 的實際輸入上限為 272K。**

在 needle 測試中，模型於伺服器回報 `371,668 input_tokens` 時仍成功，
並正確回傳放在輸入最前端的唯一識別字；增加 300 個單 token 填充單位後，
Codex 回傳 context window exhausted。依相鄰成功樣本的 token 斜率估算，
此測試設定下的可用輸入邊界約落在 `371.7K` 到 `372.0K`。

這是此帳號、此日期、Codex 0.144.1、低 reasoning effort 與此 payload 的
「可接受輸入邊界」，不能直接等同於官方 nominal context window，也不能據此
斷言總 context window 恰為 372K 或 400K。

* * *

## 宣告值與實測值

| 來源 | 數值或結果 | 判讀 |
|---|---:|---|
| 本機 `models_cache.json` | `context_window: 272000` | Codex catalog 宣告值 |
| 本機 catalog | `effective_context_window_percent: 95` | 對應 Codex 顯示的 258,400 有效值 |
| needle 成功點 | `371,668 input_tokens` | 可讀取最前端識別字，非單純前端截斷 |
| 下一個鄰近失敗點 | 追加 300 個單 token 填充單位 | 回傳 context window exhausted |

**catalog 的 272,000 與本次後端實際可接受輸入不一致。** 可能原因包括
catalog 過時、catalog 值用於客戶端壓縮策略而非後端硬限制，或後端按模型／
帳號套用不同設定。現有資料不足以在這些原因中唯一判定。

* * *

## 關鍵測試資料

- 成功：`test-data/cli-results/cli-needle-repeat-359500/result.json`
- 鄰近失敗：`test-data/cli-results/cli-needle-repeat-359800/result.json`
- 明顯超限：`test-data/cli-results/cli-needle-repeat-500000/result.json`
- catalog：`test-data/model-catalog.json`
- 每個結果目錄同時保存 `prompt.txt`、`invocation.json`、`stdout.jsonl`、
  `stderr.txt` 與 `result.json`。

* * *

## GitHub issue #4126 的可信度

該 issue 記錄的是 `gpt-5.5`，不是 `gpt-5.6-luna`。其中下列觀察可由頁面
內容支持：

- Claude Code 請求帶有 `context-1m` beta header。
- 某些大請求收到 context window exceeded。
- 作者觀察到的最大成功 usage 約為 270,548 tokens。

但「硬上限為 272K」仍不是該 issue 已證明的事實：

- 最大成功樣本不等於真正邊界。
- issue 沒有提供第一個 context error 請求的精確 token usage。
- HTTP `Content-Length` 不能直接換算 token 數。
- `context-1m` header 只證明客戶端宣告能力，不會自動擴大另一模型的上限。
- issue 被 `Closed as not planned`，頁面沒有維護者確認 272K 的說明。

因此，**issue 可視為可信的個案錯誤報告，但不足以證明所有 Codex OAuth
模型的上限都是 272K，也不能套用到 `gpt-5.6-luna`。**

* * *

## 驗證限制

- OpenAI 公開文件確認 GPT-5.6 Luna 存在並定位為高速、低成本模型，但目前
  查無公開 context window 數值。
- 直接將 `tokens.access_token` 當最終 bearer 呼叫 Luna 會收到
  `404 Model not found`。Codex 0.144.1 會以該 access token 啟動必要的短效
  agent identity 流程，因此有效測試使用 `codex_cli_probe.py`。
- 測試資料未保存 access token、refresh token、id token 或 account id。

參考：

- <https://github.com/router-for-me/CLIProxyAPI/issues/4126>
- <https://learn.chatgpt.com/docs/pricing#what-are-the-usage-limits-for-my-plan>
