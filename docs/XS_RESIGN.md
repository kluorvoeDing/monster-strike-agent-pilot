# iPhone XS 越獄重簽（約 1 分鐘）

到期時間：**2026-12-29 20:26**（12/22 重簽後從手機上的描述檔讀出）。免費 Apple ID 每 7 天要重簽一次。

到期提醒和主手機、iPad 合成一則（`../../auto-renew/renew.sh`，剩不到 48 小時的晚上跳通知）；三台建議同一天簽完。看三台的到期時間：`bash ../../auto-renew/renew.sh --status`。

還沒到期、手機也沒重開時，越獄照常能用。到期後一旦重開機，要先重簽才能恢復越獄。

## 開始前

- XS 用 USB 直接接 Mac，解鎖，停在主畫面。
- 先停掉用 XS 的腳本，不要在刷關途中重簽。
- **不要把 XS 重開機，也不要更新 iOS。**

## 步驟（用 Xcode 簽，12/22 實測成功）

1. 執行（只簽不裝就拿掉 `install`）：

   ```bash
   ~/tools/dopamine-xs/xcode-sign/resign.sh install
   ```

   它會向 Apple 申請新的 7 天描述檔、簽好 `Dopamine.ipa`、直接蓋掉 XS 上原本那份（bundle `com.opa334.Dopamine.<團隊代號>`）。
2. 從手機讀新的到期日，確認有延後：

   ```bash
   ssh iphonexs 'grep -a -h -A1 ExpirationDate /var/containers/Bundle/Application/*/Dopamine.app/embedded.mobileprovision'
   ```

3. 在 XS 打開 Dopamine，打得開就好，**不用按 Jailbreak**（越獄還在）。
   若跳出「未受信任的開發者」：設定 → 一般 → VPN 與裝置管理 → 信任。

## 失敗時

| 狀況 | 做法 |
|---|---|
| Xcode 說帳號要重新登入 | Xcode → 設定（⌘,）→ Accounts，由使用者重新登入簽 XS 的那個 Apple ID（團隊代號寫在 resign.sh）；iPad、主手機用的另一個帳號不要移除 |
| 說憑證數量已滿、要撤銷憑證 | 先停，問使用者 |
| 找不到 XS | 換 USB 孔或線，解鎖後按「信任這部電腦」 |
| 說 App 數量已滿 | 免費帳號同時只能簽 3 個 App，先停手 |

## 為什麼不用 Impactor

12/22 用 Impactor 2.7.3 失敗：先是 `Developer API error 1100`（存的登入失效），清掉重登後變成 `HTTP 503 GsService2`。
它登入時報的電腦身分（`macOS;…`）會被 Apple 直接擋掉，官方問題區 claration/impactor#305 有同樣的實測，新版還沒修。Xcode 走官方登入，不受影響。
