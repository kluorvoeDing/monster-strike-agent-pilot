# 怪物彈珠 agent 守則

唯一規範,動手前必讀;衝突以本檔為準。對使用者用繁體中文。

## 1. 七條紅線(違反就停,問使用者)

1. **不花寶珠**(石頭/鑽石):不買體力、不接關。畫面有接關/CONTINUE/購買/付款/轉蛋/商店就不點、停止。
   - 「無接關」是結算獎勵名;「無接關獎勵中保證出現」只拿掉這段固定字,同行其餘照查(`is_continue_or_purchase`)。
   - 打輸:奇蹟罐/再次挑戰按「否」;`retry_offer` 只點底部「主選單」。
   - 怪物箱滿:停,擴充/合成/出售都不點。徽章滿:只點「關閉」,絕不點「交換」。
   - 例外一(11/21 同意):簽到(`gacha_signin.py`+`reward_screens.py`)任選徽章>=40 時抽「保證1體★6限定角色!10連轉蛋」(扣徽章 40,不用寶珠)。須全符合:標題有「限定」、不是獸神祭、同列價格 40、確認框寫「任選徽章40張」且無「寶珠」、抽完徽章剛好少 40;任一不符就停。其他轉蛋(含 13 週年人氣投票)只看不抽。
   - 例外二(11/28 要求):活動最後簽到日(`SPEND_ALL_DAY`=2026-11-29 或 `--spend-all`)簽完抽光徽章,順序 40(限定)->20->10,都扣徽章不用寶珠;20/10 只對價格,靠確認框「任選徽章 N 張」+無寶珠字樣+抽完剛好少 N 擋錯,不符全停。最後一抽直接回主選單記 `draw_unverified`。
   - 例外三(12/27 使用者指定):刷羈絆的主帳停在遊戲「商店」首頁時,連看兩張都是才點底部「主選單」回去繼續(`S.shop_step`,同一場最多 3 次,之後只退主帳;暫停中不動它);商店裡的東西一律不點,有彈窗/付款/接關字樣或分頁被蓋住照舊全停。其他角色、其他腳本看到商店照舊停。
   - 任選徽章活動 12/1 已結束,`gacha_active()` 拒絕啟動。
   - `box_care.py` 只在使用者要求時用:素材清單與確認框滑到底看完,有一般角色/鎖定/寶珠就停;出售/擴充/獸神化確認框只點否/取消/關閉,底部只點主選單/怪物;看不清就不點。
2. **只用帳上已有的體力罐**回體力(所有裝置與模式,含 iPad、連線加入者);`allow_stamina_cans` 關=活動/書庫/連線體力不夠就停;持有數讀不到或為 0、畫面有寶珠/購買字樣就停(`common.stamina_step`)。
3. **不碰獎勵關**(獎勵關/活動獎勵/限時獎勵等特別關卡;分不清先問)。一般過關獎勵不算:書庫篩「獎勵未領取」、領初次過關寶珠可以;12/6 起 A28 可重打已領獎的無陷阱書庫關(只透過篩選 `nav.reward="any"`);其他帳號先問。
   - 書庫絕不點「再挑戰」;EXTRA CHANCE/EX 追加關一律放棄。
   - 可能打輸的高難關,進去前先問。
4. **必釋放手機**:結束或卡住都要 `phone_release_owner`(`with iPhoneClient()` 自動放)。
   - 12/9 使用者:不在家時 iPad 不准釋放;用 MS_KEEP_IPAD=1(值正好 "1"),收尾不 release_owner,其他裝置照舊必釋放。
   - 裝置鎖/帳號鎖(`devlock.py`;本節 msctl 工具都在 `../../msctl/`):帳號鎖存回+同步完才放。測試/評估用 `MS_LOCK_DIR`/`MS_SHOTS_DIR` 隔離,指揮艙測試用 `MS_CONSOLE_DATA`+別埠,不碰 8765。
   - 存檔:`switch()` 覆蓋前必檢查;身分不確定絕不退回 `saveback`;不改成延後存回;`rescue_1130.py` 不再跑;刷羈絆時不在小帳手機手動換帳號;小帳遊戲不關(`save_live`+`keep_open`;例外:刷羈絆暫停滿 30 分鐘自動停止時要關,12/27 使用者指定);keep 遇「這台是舊的」完全不碰;同帳號兩向待同步不自動同步。
   - `locks/care_<裝置>.json` 不手動刪;有標記時不用 `crawl.py`、`msctl.py` 指令列、改名、MSSwitch、每日任務。
   - 不新增 iphone-use 連續截圖迴圈;辨識不用鏡像畫面。例外(12/23 使用者同意):iPad/主手機「拉弓看箭頭」探測可用 `phone_record` 短錄約 2 秒來讀箭頭(`aim_film.py`),錄完即停、沒用到的即刪;其他用途不准。改 `web_console.py` 後一定重開指揮艙。
5. **不猜座標**:沒看過畫面不准猜。點擊一律走寫日誌的包裝(`nav_tap`/`tap`/`dev.tap`/`dev.drag`),不准直接 `dev.m.sh("touch ...")`。
   - 認不出畫面就存圖,連續認不出就停;同點連點 5 次沒進展就停(`SAME_TAP_LIMIT`);統一引擎另擋兩點交替 5 輪(`tap_guard`)。
   - 每發要有畫面上看得到的目標;禁止輪流角度、固定角度、盲射、保底拉弓。找不到自己的球:拉弓不放手看箭頭定位(12/22 使用者指定,`aim_probe.py`),看不出來就回起點取消;沒有看得到的目標就不射。
   - 主手機/iPad 不會自己開遊戲:先確認遊戲在前景;遊戲畫面出現前、iOS 主畫面只等不點。
6. **實測限 1-2 場**:邊跑邊看畫面(不只看 log),第一個不對勁就停,不准改一行就重開。異常先存 fixture、補會失敗的測試、修好通過再重開。
   - 單人中斷的關卡一律接回,永遠不按「不重開」;連線照樣停。例外:明確設 `MS_DECLINE_RESUME=1`(值正好 "1")且本場尚未出擊時,才放棄舊中斷局(否→不重開各最多 1 次)。
   - 舊腳本關卡停用中,移到新引擎並實測前不開放。
   - 改遊戲設定或換隊伍先問(已同意:A01「顯示回合順序」ON;書庫 iPhone 7/8 照關卡 `team` 換隊;12/9:活動關卡檔寫了 team 時,A28 在 iPhone 7/8 照 team 換隊(xmas_king=隊伍4、xmas_queen=隊伍5,12/13 指定))。新關卡請使用者指定隊伍。
7. **禁止主動 `git push`**(使用者明確要求除外)。

## 2. 審查與紀律

- 一般重構/UI/文件:`python3 tools/check_nav.py` 全過即放行
- 紅線/裝置控制(點擊/鎖/釋放)/存檔切換(switch/存回/同步):check_nav 全過後須使用者或 `opus-worker` 審 diff 才實測
- 新導航:`tools/fixtures/` 真實畫面->唯一文字判斷->`tools/test_*_nav.py` 重播(正常/危險不點/認不出停;手動重建須註明、不可單靠)
- 修 bug/實戰流水帳/歷史脈絡只寫 git commit,嚴禁追加進本檔;結論寫進 §4 docs
- 戰鬥演算法/常數微調先訂量化 KPI,連 2 輪無 ≥10% 實質增益即停損換架構

## 3. 模組地圖(新開發一律 import `ms.*`;舊名靠 shim)

- `ms/core/`:devices orbs runner(小帳任務骨架) safety(紅線判斷) team_snap
- `ms/battle/`:eyes turn tracker view terrain(看盤) tactics(出手) planner(路線) loop shot_log review(收工檢討,CLI `battle_review.py`)
- `ms/screens/`:common(羈絆/彈窗) coop event library training
- 根目錄:入口 `web_console.py`+`console.html`(指揮艙) `farm_{bond,coop,event,training}` `{friend_links,hero_check,rename_accounts}`;18 個舊名 shim;9 支停用舊腳本(指揮艙參照檔名暫留)與 `pilot.py`,見 `legacy/README.md`
- `legacy/`:`{farm_asagiri,runner,reward_screens}`(根目錄留 shim);舊測試 `tools/legacy_tests/`(`--include-legacy` 才跑)
- `ms_pilot/` iPhone 客戶端;`stages/<id>.json` 關卡;`config.json` 不手改

## 4. 領域文件 `docs/`(改前讀)

- 戰鬥/找球/路線 BATTLE_SPEC;導航/OCR/彈窗 PITFALLS;打法/每發紀錄 STRATEGY_REVIEW;歷史 `archive/` 平常不讀

## 5. 回報格式

結論/改動(檔案+一句話;觸及紅線標明附 diff 摘要)/驗證(指令與結果;是否實機)/猜的座標或判斷、風險(沒有寫「無」)
