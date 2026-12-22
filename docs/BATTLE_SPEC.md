# 戰鬥規格（現役結論）

只放現在有效的座標、常數、準度基線、已知盲點與出手規則；數字以程式為準，改程式常數要同步改這裡。
推導過程與歷史量測在 `docs/archive/ROUTE_PLAN_LOG_202612.md`（程式註解裡的 `docs/ROUTE_PLAN.md` 就是它）。打法檢討見 `docs/STRATEGY_REVIEW.md`。

**裝置現況（2026-12-22）**：小帳手機是 iPhone 8 和 iPhone XS（`iphonexs`）；iPhone 7 在 2026-12-16 退役，不再使用。下面寫「iPhone 7／8」的座標和數據是當時量的，iPhone 8 照用（兩台同為 750×1334）；XS 是另一種比例，只有明寫 XS 的項目量過。

## 1. 座標與常數（遊戲座標 750×1334）

| 項目 | 值 | 程式位置／備註 |
|---|---|---|
| 球心可到範圍 | iPhone 7／8：左 35、右 715、上 170、下 944.5 px（左右牆距 680、中心 375） | `route_planner.FIELD = (0.04667, 0.95333, 0.12766, 0.708)`；其他台見下方「各裝置 field」 |
| 球碰撞半徑 | 40 | `route_planner.BALL_R`；框都是和 40 一起量的，不要單獨改 |
| 球號左右偏差 | 第 1 顆 +0.75、第 2 顆 +2.35（暫定）、第 3 顆 −5.5、第 4 顆 −3.0 px | `battle_view.LABEL_DX`；球號、球圖、部分球圖都要補，OCR 不補 |
| 球心在球號下方 | 0.030＝40.02 u（iPhone 7／8 的比例值；別台用 `view.label_dy(h)`，固定 40.02 u） | `battle_view.LABEL_DY`／`LABEL_DY_U` |
| 開場球位 | 修正後 0.200／0.399／0.600／0.800（等距） | `ball_tracker.OPEN_X` 存的是修正前原始值 (0.199, 0.396, 0.607, 0.8035)，找球用原始值 |
| 球號樣板 | 門檻 0.68、搜尋 y 0.065～0.70 | `battle_view.TPL_MIN`、`LABEL_Y` |
| 最上排半張球號 | iPhone 7／8：y 0.095～0.135、門檻 0.70、分數封頂 0.84；別台用 `ref_y` 依平移換算 | `TOP_Y`／`TOP_MIN`／`TOP_SCORE_CAP`；低於 `ball_tracker.SURE` 0.85，只找球不記樣子 |
| 小怪框 | 血條推框 `BOX, BOX_UP = (0.96, 1.0), 0.36` | `route_planner`；只用少數碰撞配過，改窄改矮驗證都沒變好 |
| 血條下緣 | `pale` 亮度 >135（最下排有陰影） | `battle_view.bar_frames` |
| 羅亞 BOSS 框 | 中心偏下 9、半寬 108.5、半高 105 | `assets/boss/roa_positions.json` 的 `hit`；左側沒量，當成對稱 |
| BOSS 位置樣板 | 門檻 0.55；只有 `kemono`、`roa` | `battle_view.BOSS_MIN`、`assets/boss/` |
| 地形門檻 | 方塊 0.87、傳送洞 0.85、弱點板 0.75 | `terrain.BLOCK_MIN`／`HOLE_MIN`／`PANEL_MIN`；被遮住會漏 |
| 輪到誰 | 卡浮起 12 px、圓牌門檻 0.85 | `turn_view.RAISE`、`BADGE_MIN` |
| 撞兩隊友 | 路程 700u、球心距 55u、前後 1°、貫通長層 1200u、反彈層框倍數 0.85／1.0／1.15 | `route_planner.COMBO_U`／`COMBO_BOUNCE_U`／`COMBO_D`／`COMBO_JITTER`／`COMBO_LONG_U`／`COMBO_BOX_SCALES` |
| 聚能 | 新引擎按住 30 ms＋拉 `shot_ms`（預設 440）；訓練冒險 160 ms；拉長 0.18 | `farm_event`（`drag_hold_ms`）、`event_screens`、`farm_training.SHOT_MS`／`PULL` |
| 停手計時 | 單人 40 s 沒有目標、90 s 認不出輪到誰就停；20 s 沒看畫面就忘掉球位 | `farm_training.NO_BASIS_S`／`NO_TURN_S`、`battle_eyes.GAP_S` |
| iOS 主畫面計時 | 等遊戲開起來的時間不算進一關時限，一場累計最多 35 張主畫面；超過照算到時限就停。連續一直是主畫面：越獄機每 5 張用 uiopen 重開、第 35 張停，主手機／iPad 第 11 張停 | `loop.HOME_RESET_MAX` |
| 原始錄影上限 | 8 GB，從最舊、已追好路線的刪；`.track.json` 永遠保留 | `shot_log.MAX_FILM_BYTES` |

- 角度顯示一律 0° 向右、90° 向上；拉弓方向＝發射方向的反方向。
- 球上標 1st～4th 才是球號；1P～4P 是玩家編號（一人兩顆會重複），不能當球號。球號顯示是帳號設定，不是裝置差異。
- 兩人房：房主 1、3 號球，加入者 2、4 號球。
- 換關（BATTLE +1）球會重排（跨關中位數移 73 px），別人回合也可能被推開：只用這一回合看到的位置。
- **各裝置 field**（`PROFILES[*]["field"]`）：main16pm `(0.04667, 0.95333, 0.19448, 0.66931)`、ipad `(0.04667, 0.95333, 0.0944, 0.69845)`、iphonexs `(0.04667, 0.95333, 0.19280, 0.66952)`（2026-12-16：main16pm 往上 4 u；實機畫面量牆差 <2 u）。
  推導（2026-12-08，`tools/measure_device_fields.py`，只讀硬碟截圖）：兩台縮成寬 750 後大小與 iPhone 8 相同、只是上下平移；用同場同秒（bond 20261104-224806）背景配準量平移，main16pm +146.79 u（64 組）、iPad −49.31 u（54 組），三種方法交叉差 ≤1 u；iPhone 8 的 field 平移後即得。左右牆不變。
  `view.y_shift(h)`／`ball_y`／`label_dy` 把 iPhone 8 的 y 常數換成別台（球心固定在球號下方 40.02 u）；`TOP_Y`、`LABEL_Y`、`BALL_Y_MAX` 同理。三台都能用 `aim: "route"`／`smart`；**main16pm 的路線只用離線截圖驗證過，沒有實機；iPad 2026-12-08 書庫 `lib_warp`（極）實機 1 場過關（過關不代表路線準）。**

## 2. 引擎準度基線

每列條件不同，看各列備註。錄影分析一律看真正拍照時間（`tools/film_frames.py`）；12/5 起的書庫資料排除追丟（軌跡 <600 px、空檔 >1 s、2 s 後才追到）。

| 項目 | 數字 | 條件／備註 |
|---|---|---|
| 出手角度 | 中位數 0°，10%～90% 在 ±0.4° | 書庫 60 張/秒錄影前 160 px 直線段，iPhone 7 41 發＋iPhone 8 107 發；>1.5° 的都是追錯球 |
| 牆反彈點 | 離預測牆中位數 0.3～0.6 px（n＝267） | iPhone 7 書庫＋羅亞錄影（30 張/秒為主），清理後軌跡 |
| 貫通球路線 | 平均差 4.4 u（38 發、111 點，沒參與校正） | 獸族大小姐兩台連線，`tools/score_route.py` 用連拍截圖上的球位點（非錄影） |
| 貫通球預測碰到的隊友 | 0～450u 96%、450～700u 82%、700～1400u 6/6 | iPhone 7 A28 書庫 58 發，照實際出手方向 |
| 反射球路線 | 前 300u 全對約 56% | 書庫可比的反射球 39 發；錯在第一次碰到附近的怪，不是角度 |
| 羅亞 `compare_film`（非獨立） | 反射照規則 73%／不用規則 27%；貫通 100%／75% | 12/1 iPhone 7／8 錄影（30 張/秒為主）；也拿來調過引擎，只能同一列互比 |
| 羅亞正式驗證 `tools/freeze_eval.py` | 照規則 34%，**未過**（標準 70%） | 傳送洞、轉送牆干擾多；反射型還不能拿來自動選路線 |
| 撞兩隊友（`aim: "combo"`，95 發） | 規劃得出 69%；第一層錄影上碰到 ≥2 顆 91%、長層 75%、退回最近隊友 48%；整批 77% | 12/6 書庫「無陷阱」「極」，A01 反射＋貫通、A28 反射，iPhone 7／8；`tools/combo_eval.py`，碰到＝線段距離 <80 px |
| 反彈層（`tier=bounce`） | 離線覆蓋率 42%→53%；碰敵人後才預測的隊友 8 顆中 6 顆碰到 | iPhone 8 書庫 243 發反射球截圖（146 發有錄影）；**還沒實機驗證**，錄影上不如退回最近隊友（48%）就關掉 |

- 瓶頸是規劃覆蓋率（反射球隊友常在第一隻敵人後面），不是照規劃的準度。
- 改引擎前一定先跑 `tools/compare_film.py`；判斷撞到什麼要看影片（藍色六角形＝牆或方塊），不能只看角度。

## 3. 已知視覺盲點

- **無樣板 BOSS**：只有 `kemono`、`roa` 有位置樣板，書庫等其他關的大隻 BOSS／ENEMY 引擎看不到，預測線會直接穿過。
  - 畫面上方紫色 BOSS／ENEMY 血條可判斷「這一戰有 BOSS」，但位置與碰撞框還沒有通用做法；用圖案外框當框反而變差。
  - 使用者規定：不再新增每關 BOSS 位置樣板；碰撞框要通用判讀（`tools/hitbox_points.py` 從錄影還原反彈點當標準答案）。
- **移動陷阱**：深灰方板＋橘色箭頭，球經過就照箭頭方向移動（圖 `docs/diagonal_blocks.png`）。
  - 書庫「無陷阱」篩選不會排除它；`terrain` 認不出，路線經過它就算錯。
- **一擊穿過小怪**：反射球撞到低血量小怪常一擊打死、直接穿過，不會彈開。
  - `bar_fill` 讀到的多在 0.8～0.94，分不出會不會被一擊打死；所以反射球不延長到長層，反彈層要 9 種變化都一致才用。
- 其他還不會：轉送牆（沒有反轉送牆的球算到就停）、傳送洞出口不固定、減速壁、重力（只扣路程）、停球位置（不能宣稱會走位）。地雷、傷害壁只扣分或增傷、不改路線（見 §6 地形對策表）。
- 兩顆球疊在最上排、球號都被 BOSS 血條蓋住；或同一隻角色兩顆疊在一起：分不出就安全停下（正確行為）。只有單顆被蓋住、另外三顆都確認時，由 ONNX消除法補位（§4 球位）；疊球、已知 <3 顆照舊停——除非開了「看箭頭找球」（§4，2026-12-22，越獄機，預設關）。

## 4. 出手規則摘要（單人、連線、刷羈絆共用）

- 每一發都要有畫面上看得到的目標；沒有輪流角度、固定角度、盲射、保底拉弓。找不到就不射。
- **輪到誰**（`turn_view`）：SS 紅圓牌（輪到的卡上移 12 px）→ 卡面 → 橘色條（限看過原位、這場沒認錯的卡）；看圖失敗或兩張都像浮起都回 None。連線要連續兩張確定輪到自己才拉。
  - **隊伍列 hud**（`ms/battle/hud.py`，hud_v1 小分類器，2026-12-13）：四張卡各分 turn（active／thinking／idle）與 SS（none／ok1／ok2／armed），門檻在 `assets/vision/hud_v1.json`；`active_slot()`、`ss(k)` 沒把握回 None（不猜）。`Eyes.see` 每張戰鬥畫面看一次（`Eyes._hud_turn`）：
    - hud 有把握輪到第 k 顆、既有規則也說 k：照舊（依據不變，日誌另記 hud 同意）。
    - 既有規則認不出（沒有卡浮起、第 k 張是「?」）而且四張 turn 都 ≥ `HUD_SURE_P` 0.9：用 k，依據寫 `hud`。
    - **否決**：既有規則說別張（或兩張都像浮起、第 k 張確定在原位）：這一張不認輪到誰（不射），日誌每 `HUD_LOG_S` 5 秒最多一行。hud 沒把握時不會自己生出回合。
    - 連線另用 `hud_thinking`（四張都有把握、思考中最多一格）補 OCR 漏讀的「思考中」。
    - **省 OCR**（`eyes.HudGate`，單人 loop、連線 farm_coop；只在越獄機 iPhone 8、XS：`cheap_look`、真的 `Device`；主手機／iPad 走 iphone-use 截圖不用，紅線 4）：下面全部成立時這一張只截圖＋hud、不做全畫面文字辨識：連續跳過 < `HUD_SKIP_MAX` 2 張（至少每 3 張全文辨識一次；以張數為主，因為 iPhone 8 USB 截圖就要約 1 秒）而且離上一次全文辨識 < `FULL_OCR_MAX_S` 4 秒（保險）；四張 turn ≥0.9 而且 SS 都有把握（`hud_sure`）；四張 turn 和上一張完全一樣；沒有該出手的卡（單人四張都 idle、連線沒有 active）。跳過的那一張呼叫端什麼都不做。代價：結算、彈窗、接關畫面從出現到被看到，最壞約 3.5～4 秒（iPhone 8 每張截圖約 1 秒、最多連續跳 2 張）。
    - `MS_USE_HUD_ONNX=0`（每次呼叫重讀）：hud 全部關掉，輪到誰、SS、OCR 都回到舊路徑；模型載入失敗也一樣。測試要測舊規則本身時用它（`tools/test_coop_think.py` ③、`tools/test_battle_rules.py` `rounds()`）。
  - **連線：隊友「思考中」交叉通報**（`farm_coop.think_turn`，2026-12-11；和圓牌／卡面並存，圓牌能認就照原本）：自己的圓牌被 SS 的 OK 蓋住時（12/11 02:26:51→02:27:54 主手機第 3 顆空等，`tools/fixtures/coop_think_1211`），用別台隊伍列上的「第 k 格思考中」確認輪到自己。
    - 前提（離線驗證，沒有實機）：(a) 自己的回合，自己的畫面不顯示思考中——12/9～12/11 三、四人房 413 張出手前畫面 0 張有思考中，312 張「別人回合」畫面讀到的格 0 次是自己的格；(b) 各台隊伍列格號一致——A 台讀到「第 k 格思考中」後 ±30 秒內出手的那一台，自己算的格號都是 k（303/312，其餘 9 次是那一發沒有紀錄），中間沒有別格出手；同一時間各台讀到的名字也對得上。格號每間房會變（加入順序），`new_room()` 清掉。讀到的思考中格記進 excl（推自己格號用）要有佐證：同一台連續 2 張、或別台 3 秒內也讀到同一格。
    - 成立條件全部要有：k 是自己的格、自己這張是戰鬥畫面且沒有任何思考中、自己的圓牌／卡面沒有說是別格、不是四張卡都在原位、自己還沒出手過或上一發之後別台出過手（新的一回合；球在飛時隊友畫面常還留著思考中，不能拿來重拉）、過了重拉冷卻（`RESHOOT_S`／`DUO_RESHOOT_S`）；讀數都在全房最後一發之後、6 秒內（`THINK_WINDOW_S`，用截圖開始時間）；這一格從全房最後一發之後第一次被看到（思考中或浮起）起不超過 25 秒（`THINK_MAX_AGE_S`，一回合約 30 秒，逾時換人時舊讀數還在時間窗裡）。三、四人房至少 2 台隊友（`THINK_MIN_DEVS`）時間窗內**最新的一張**就是 k、而且在 3 秒內（`THINK_FRESH_S`；讀到 k 之後有較新的一張是 None 或別格就作廢）；兩人房對方最後 2 張都是 k（`THINK_DUO_N`）、最新那張在 3 秒內。房主兩格同時成立就不用。
    - 成立後 turn＝k（`TC.choose`、SS 的格、紀錄都用 k；紀錄 `turn_how`＝「隊友思考中互報」，發射文字也標），球只用依據最早那張截圖之後看到的位置（不用 `eyes.turn_t`：圓牌一直認不出時它可能從沒設過）；找不到自己的球照樣不射。出手順序（1→2→3→4）只寫在日誌交叉印證，不拿來決定。
    - 已知風險：極少數逾時換人的邊角（隊友整回合漏讀、只在逾時前最後 1～3 秒讀到兩張）可能在別人的回合拉弓——遊戲不會射出，但可能點到自己卡上的 SS OK、並寫進一發假的出手紀錄（也會推進全房最後一發的時間）；實測時要對照日誌與 `shots.jsonl` 裡標「隊友思考中互報」的那幾發。
    - 已知限制：OCR 常漏讀思考中（主手機 552 寬的圖同一回合 4 張常 0 張讀到；iPhone 8 一張有一張沒有），所以互報不一定湊得齊，湊不齊就照舊等。
  - **全房空等診斷**（`farm_coop.diag_line`，取代每台 90 秒 idle 日誌）：全房 15 秒沒人出手（從全房最後一發、開打、或最後一次有台看到四張卡都在原位算起）且 3 秒內沒有任何一台讀到思考中，每段空檔在 event.log 記一行「[診斷]」（輪到哪 P、各台畫面／看到第幾顆／最近思考中／找不到球）。正常節奏同場兩發間隔中位數 18 秒、p90 24 秒（12/10～12/11 四台）。圓牌看得到時正常節奏不會記；圓牌全被 OK 蓋住時「球飛＋敵人行動」超過 15 秒的空檔仍會記（離線估計每小時戰鬥約 20～40 行的上限情境）；另一條 B（`DIAG_PEND_S` 30 秒）：同一個待出手格 k（有台看到 k 浮起或讀到 k 思考中；剛出手那一格不算，換格就重算）持續 30 秒全房沒人出手也記，補 A 擋掉的「隊友一直讀到思考中、本人卻不出手」（12/11 02:27:10 iPhone 7 讀到第 3 格思考中→02:27:54）；同一段空檔 A、B 合計最多一行，行內標 A／B。30 秒依據：同場間隔 p90 24 秒、超過 30 秒約 11%（從出手算；B 從輪到的人開始算，會更少）。
- **球位**（`battle_eyes.Eyes`，一場一個）：
  - 第一次出手只用這一回合看到的位置；同一顆再拉，要上一發之後最後兩張都看到、而且沒動。
  - 暫停、離開遊戲、非戰鬥畫面、20 秒沒看：全部忘掉。
  - 同一回合看過球離開出手位置就不再重拉；出手時不知道球在哪，同一顆不能只因球停住再拉。
- **球的樣子**（`ball_tracker`，沒有球號時用）：
  - 只在「自己按出擊、第 1 關（換算過的波次，見下條）、輪到第 1 顆、沒人射過」時記；四個球號都看得到要 2 張，否則 5 張（高度取中間值、不算血條面板以下），每顆每張都要在 16 px 內找得到。
  - **波次**（`eyes.wave_step`／`wave_read`，單人主迴圈每張戰鬥畫面算一次）：自己按出擊的新一場從 1 開始，還沒人射過（`eyes.fresh`）時不動；之後只收目前 +1、+2（4 讀不到時 3→5 合法），變小、跳太多（main16pm 把 1 讀成 7）、讀不到都不換。接回或沒按出擊時第一個讀到的照收。開場判斷、收圖模式、友情試打都用換算過的讀值（讀不到仍是 None）；紀錄的 `battle` 是原始讀值。連線、刷羈絆照舊用單張 `battle_no`。
  - 球站著也有動畫（上下約 6 px、光暈、齒輪）：不能用固定位置比兩張圖；測試必須用真的連續畫面。
  - 用球號記到的要在兩個不同回合看過才用；同角色分不出就都不用；看不出輪到誰時不記。
  - 上一場的樣子（`Eyes.carry`，`_last.pkl`）卡面逐格對上才沿用；幫手格不帶；衝突就丟掉沿用的。
  - 部分球圖：單人、另外三顆都找到、離別顆 80 px 以上、連續兩張同一處才用。
  - **ONNX消除法**（`eyes.Eyes._eliminate`／`_elim_step`，來源標籤 `ELIM_SRC`＝"ONNX消除法"；需 board_v3 的 `ally` 類且這台可用，`ally_usable`）：輪到的那顆 k 這一回合沒被任何既有方法（球號、球圖、文字、1P～4P）看到、也還沒拉過，另外三顆這一回合都確認過位置，才用 v3 的 `ally` 框扣掉已知三顆推出 k。
    - 「另外三顆確認過」只算看得到編號的來源 `ELIM_KNOWN_SRC`＝球號／文字／放大文字／玩家編號／編號樣板；球圖、部分球圖不算（可能是 tracker 認錯顆）。某顆最新位置是球圖時（`_real`）改用同回合較早的編號位置（prev）。圖高要符合這一台（`elim_candidates` 檢查，別台的圖不用）。
    - 條件全部成立才用：`elim_candidates` 剩剛好一個框、信心 ≥`ALLY_MIN` 0.70（0.30＝`ALLY_FLOOR` 以上的別的框都算競爭者，多一個就不用）；框中心在 field 內（外放 `ELIM_FIELD_PAD_U` 10u）、已知三顆一對一認領框（`_claim`）：`ELIM_MATCH_U`＝50u，每顆已知球認領 50u 內最近的一個框，兩顆不能搶同一個框；`ELIM_TWIN_U`＝60u，心距 <60u 的疊著的已知球可以共用一個框；`ELIM_SEP_U`＝55u，認領完剩下的框只要有任何一個離已知球心 <55u 就整張不用；三顆已知球都要認領到框；上一張（同回合同一顆）也剩一個框、兩框中心每軸差 ≤`ELIM_STILL_U`（9u，同 `still()` 的 `STILL`）。
    - 位置記在截圖時間 −`ELIM_T_EPS` 1 ms：之後任何標籤、放大文字找到 k 一律蓋過它；只補空位，永遠不拿來重拉（`still()` 要 pos 時間＝seen_t）、不餵 `ball_tracker`。下一張沒有再確認（剩 0、2 個、框動了、偵測失敗）就收回，每張重新確認。
    - 連線：兩人房另一台這一回合真的看到的位置蓋過自己的消除法位置（`farm_coop`）。日誌（「暫用 ONNX消除法…」）寫進 event.log（連線、單人）／bond.log（刷羈絆）；這一發的 `why`／文字加「（位置：ONNX消除法）」（`loop.ELIM_NOTE`，`shots.jsonl` 的 `src` 也寫）。`shots.jsonl` 的 `seen` 不放消除法位置（`loop.real_seen`；`balls`／`src` 照寫），這些發不進 `score_route`、`compare_film` 這類乾淨樣本工具。
    - 驗證（離線，**沒有實機驗證**）：12/10 停下的 13 次「找不到自己的球」中 12 次有截圖（`tools/fixtures/top_ball_1210/`），救回 6 次事件（7 張，離人工球心 ≤18u），其餘 5 次安全放棄（疊球、已知 <3 顆、離已知球 <80u），1 次無截圖。留一法（12/9 20:00 後 453 張中 381 張四顆都找得到，1524 例單張；舊 80u 規則→一對一認領）：正確 1397→1429、放棄 123→90、偏 20～29u 4→5 例、認錯 0→0；擠球 112 例救回 21→66、最上排 28 例救回 1→7；全部 1908 例：正確 1700→1739、放棄 199→159、認錯 0。`tools/fixtures/top_ball_crowd_1210`（2026-12-10 20:57 四台第 4 顆球在最上排掉了）現在由兩張確認救回。兩張連續的離線樣本 0 對（兩張規則只有 03:43 iPad 一對驗證）。2026-12-10 iPhone 8 `xmas_queen` 實機 1 場球號都讀得到，消除法沒有觸發，仍無實機觸發樣本。`tools/eval_ally_elim.py`、`tools/test_ally_elim.py`。
- **看箭頭找球**（2026-12-22 使用者指定；`ms/battle/aim_probe.py`、`ms/battle/arrow.py`，手機端 `../../msctl/src/aimprobe.c`；**iPhone 8、XS 2026-12-22 實機驗過、預設開；iPad、主手機還沒有**）：
  - 做法：以上都找不到自己的球時，按住戰場中央往左／右拉到底、拍兩張、**移回起點再放手**（約 0.5 秒），用畫面上的瞄準箭頭算球心；隔 2 秒（`CONFIRM_S`：聚能滿格放手後球約 0.7 秒才飛，太早看分不出）再看新畫面確認同一回合、別的球沒動，才記成來源「箭頭」，之後照一般流程另外拉一次發射。探測和發射分成兩次手勢：路線規劃要 0.3～1 秒以上，不在按住時等。
  - 箭頭外形（13 段實機錄影）：以球心為中心，箭尖、箭尾離球心都＝手指拖的距離（iPhone 8 120 點、XS 146 點），倒鉤半寬 32 點；箭尖會頂到畫面邊緣時整支往回推 → 不用，換反方向。SS 啟動後照樣有箭頭。
  - 準度（`tools/eval_aim_arrow.py`）：13 段採用 11 段，誤差中位 3.1u、最大 13.6u；2 段不用（箭尖頂牆、盤面變化太大）。放手後 1～7 秒（球在飛、特效、面板滑出）沒有箭頭的 312 組誤認 0（加「球心不能落在搜尋範圍邊上」之前是 2 組，這條是看過那 2 組才加的）。盤面靜止、沒有箭頭最高 529 分（門檻 1000）。刷羈絆那關把錄影量到的箭頭顏色貼上去算（合成），56 個位置都對（≤7u），最低 1624 分。
  - 觸發（全部成立）：自己的畫面確定輪到自己（連線「隊友互報」、刷羈絆還沒認出自己的格號不算）、這一回合沒拉過、連續 3 張且 1.5 秒找不到、至少 2 顆別的球連兩張沒動、回合開始 18 秒內、SS 不是 armed。一回合最多 2 次（第二次反方向）。
  - 回到起點後箭頭還在、別的球動了、自己的球號出現在 >30u 外或一直在動、8 秒內換人＝可能射出去了：這台這次執行不再探測，這一發當成拉過；之後連續兩張看到球停在探測前的原位才重拉（`fired_at`），誤判不會停整場。ssh 沒回應也不再探測。
  - 「箭頭」和「ONNX消除法」同屬 `eyes.GUESS_SRC`：不寫進 `seen`、不分享給別台、不能拿來重拉；和自己疊在一起（<60u）的隊友不當目標（`aim_probe.apart`）。
  - 開關：`devices.AIM_PROBE`（一台一個）或環境變數 `MS_AIM_PROBE`：`1`＝找不到才探測；`verify`＝看得到球也探測（最多 4 次）核對球心；探測後要再看到自己的球還在原位才算過，3 張都看不到就寫「驗證失敗」、不發射；箭頭和球號差 >30u 也不算過。通過一次以前，找不到球也不用箭頭的位置發射。**每一台都要先用 verify 驗過「移回起點放手＝取消」才准打開。** 每次探測的四張圖存成 `*_probe_*.jpg`（都在放手前），放手後的畫面存成 `*_probe_4after.png`。
  - 時間：等 1.5～2 秒＋探測與辨識約 1～1.5 秒＋確認約 2～3 秒 ≈ 多 6 秒；探測兩次約 9 秒。
  - **iPad／主手機**（`devices.IphoneUseDevice.aim_probe`、`ms/battle/aim_film.py`；預設開，2026-12-23 刷羈絆實機驗過：iPad 2 次、主手機 1 次，誤差 1～3u，都沒射出去）：iphone-use 的拖曳是同步呼叫、按住時不能截圖，所以改成 `phone_record` 開始 → 等到有畫面、再錄 0.45 秒 → **一次**多點拖曳（起點 → 拉到底停 0.7 秒 → 回起點停 0.2 秒 → 放手，按壓共 1.17 秒）→ 0.25 秒後停止錄影 → ffmpeg 抽幀。
    - 哪一張是按住中只看畫面（箭頭出現到消失那一段），不用時間猜；影片方向也不猜：四個方向都和探測前的截圖比，像的只有一個才用。挑出的四張照樣進 `arrow.find`，門檻不變。「箭頭出現」逐張看同一個球心的箭頭分數（降到按住時的 1/4 或 `BACK_MAX` 以下，取低的＝消失），不看箭形裡的畫面差多少：會動的 BOSS 在箭形裡時，箭頭消失後畫面還是差很多（`tools/fixtures/aim_film_1223`）。
    - 離線量測（`tools/eval_aim_film.py`，28 段越獄機錄影搬到 iPad 橫放／直放／主手機版面、重壓 H.264 28 fps 1.5 Mbps，「縮回」是倒放的合成）：各採用 21 段，誤差中位約 3.7u、最大 24.2u，最低 1637 分；沒採用 7 段（箭尖頂牆 3、盤面在動 4）。壓縮會讓「盤面在動」的數字低幾 %：最大的兩個誤差（16.1、24.2u）沒壓縮時是 905、931 被擋掉的，壓縮後 855 上下放行（底圖都是 1 秒前的 before.jpg，實際探測的底圖只差 0.1 秒，沒有為這兩段改門檻）。負例（放手後 1～7 秒，主手機與 iPad 直放版面，左右各一次）448 組誤認 0；箭頭出現時間的下限原本是 0.4 倍時誤認 1 組（1034 分），0.7 倍是看過那一組才改的。
    - 真的主手機 `phone_record`（10/26 5 段；角度用圖擬合、長度照那支腳本的 0.20×畫面高＝163 點）：分數 3055～3329、其他地方 ≤511；疊圖看箭頭長寬對得上，沒有球心答案。iPad 真圖只有 12/22 聚能放手後定格的 3 張（底圖舊、有 FANTASTIC 蓋著）：疊圖長寬看起來和 iPhone 8 相同，但球心處的分數約 880～980、**不到門檻 1000**，不能當成支持的證據。iPad 的 `phone_record` 2026-12-23 在主選單錄過一段（沒碰螢幕）：2.0 秒 60 張、1194×834、不用轉、和截圖對得上；開始後的狀態寫 `0 frames`，延遲還不知道。
    - 開關：平常每次執行在看得到自己球時驗一次（約多 6 秒），過了才准在找不到球時用；要驗滿 4 次並留錄影，環境變數得用 `MS_AIM_PROBE_DEV` 點名，例 `MS_AIM_PROBE=verify MS_AIM_PROBE_DEV=ipad`（點名後環境變數只對名單裡的生效，其他台照預設）。
    - 錄影只開探測那 2 秒左右，不是截圖迴圈；一般、例外、停止腳本都在 `finally` 停，腳本被強制結束或卡住 12 秒由 `ms/core/film_guard.py` 停。錄影檔平常一律刪（看不懂的也刪，查問題看日誌），指定 `MS_AIM_PROBE=verify` 的那台才留成 `*_probe.mp4`（每台最多 30 段）；沒拉成（切到別的 App、準備太久、按停止）和保險程式停下來的一律刪。開始前先看有沒有別人在錄，有就不錄也不停它。
    - 送出前查前景兩次；不是遊戲、剛轉方向、準備超過 5 秒（iphone-use 自己重連最多等 150 秒）＝`skip`（沒碰螢幕，不關掉功能；verify 先看新的一張才照一般流程發射）。拖曳回應有失敗跡象、或比按壓時間還快就回來＝`unknown`（這次執行不再探測）。拖曳是一個請求，Mac 斷線推測手機還是會做完並在起點放手（沒驗過）；手機端 runner 在停住時死掉，最壞是在終點放手＝往左或右射出一發。**影片分不出「回起點才放手」和「在終點就放手」**（箭頭都會消失）：靠 verify 事後看自己的球還在原位，所以這兩台寫 `1`（或以後預設打開）也一律當成 `verify`：每次執行先驗過一次才准用箭頭的位置發射（`devices.aim_probe_mode`）。
    - 時間：探測約 4～5 秒＋確認約 2～3 秒＋選路線與發射約 2 秒 ≈ 10 秒；回合開始 14 秒後不探測（越獄機 18 秒），通常一回合只來得及一次。
- **選目標**（`tactics.choose`）：設定的目標 → 最近隊友 → 最近小怪或 BOSS，換目標要寫原因。`aim` 可選 `ally`／`slot`／`lucifer`／`route`／`combo`；`route`／`smart` 只在有 `field` 的裝置（iPhone 8、iPhone XS、main16pm、ipad；退役的 iPhone 7 也有）。
- **撞兩隊友**（`route_planner.combo`，出手前就規劃）：
  - 第一層 short：前 700u、球心 ≤55u、前後 1° 都碰到同一組 ≥2 顆；反射或不知道球型只算到第一隻看得到的敵人。
  - 第二層 long：只有貫通球，算到 1200u。
  - 第三層 bounce：只有球型已知的反射球，碰敵人照框反彈算到 700u，9 種變化都碰到同一組才用。
  - 都找不到就撞最近隊友，日誌寫 fallback。
- **球型**：讀關卡檔 `ball_types`（看影片確認過的）；有寫 `team` 時鍵是「帳號/隊伍」（例 `A28/隊伍3`）。單人第 4 顆幫手讀 `training_screens.helper_kind`；讀不到當不知道。
  - `team` 是整個關卡檔一個值：A28 全反射＝隊伍3、A01 全反射＝隊伍1、兩帳號全貫通＝隊伍2，換帳號要跟著改。
  - 能力（`skills`，代碼表只在 `ms/battle/skills.py`；`skills.normalize`：舊代碼 `mine`→`ms`、認不得的丟掉並警告一次、不會當掉）：
    - 無視型：`gravity` 反重力、`dw` 反傷害壁、`warp` 反傳送、`block` 反方塊、`wall` 反轉送牆、`fly` 飛行（踩不到地雷）；保留 `decel`、`anti_mc`。
    - 增益型：`ms` 掃雷、`super_ms` 超掃雷、`super_dw` 超反傷害壁、`super_gravity` 超反重力、`super_warp` 超反傳送（物理同反傳送）；保留 `super_decel`、`super_wall`、`mc_boost`。
    - 來源：`ball_types`（帳號/隊伍）有就用它的；沒有就用關卡檔 `route.skills`＝`[[第 1 顆], [第 2 顆], [第 3 顆], [第 4 顆]]`（球號 1st～4th＝出手順序；四人房＝1P～4P，兩人房房主是第 1、3 顆），單人和連線共用（連線 `plan_smart(…, turn, …, "", "")` 的 `ball_kind` 退回 `route.kinds[turn-1]`／`route.skills[turn-1]`）。沒寫＝沒有能力（和以前一樣）。單人第 4 顆是幫手，`route.skills[3]` 不一定是那位幫手的能力。
    - 指揮艙（`web_console.validate_stage_aim`）的 `route` 只收 `focus`／`kinds`、存檔時整個換掉：在指揮艙改打法會把 `route.skills` 洗掉，要手改關卡檔。
- **SS**（全自動 Strike Shot，所有戰鬥腳本的基本功能，預設開）：共用 `ms/battle/ss.py` 的 `auto(dev, items, pick, slot, enabled, log)`，拉弓前呼叫。開關開著、BOSS 戰、這一發不是收圖（`kind="collect"`）也不是友情試打（`friend.phase="trial"`）、裝置量過位置（`PROFILES[*]["ss"]`）、這一格（`slot`＝戰鬥隊伍列第幾張卡）的 OK 亮了才點（`dev.tap`），點完等 0.3 秒再拉；每發的 `ss` 寫進 `shots.jsonl`。
  - 開關：單人（`farm_event`→`loop`）、連線（`farm_coop`，`slot`＝`eyes.slot`）看關卡檔 `ss`（沒寫＝開，寫 false 才關；指揮艙新關卡預設開）；刷羈絆（`farm_bond.shoot`）讀 `bond_config.json` 的 `ss`（沒寫＝開）；訓練冒險（`farm_training`）預設 stage1（`--ss-mode off|stage1|stage2`、`--no-ss` 關）。
  - 三段設定（`ms/battle/ss_mode.py`，唯一的正規化工具）：`off`（存成 false）／`stage1`（true，沒寫的預設）／`stage2`（"stage2"，等第二段）；`ss.py` 一律用 `normalize(值, default="off")` 讀，不用 `bool()`。
  - 隊伍列 hud 與 SS（`ss.auto`，見 §4 輪到誰的 hud）：
    - hud 說這一格 `armed`（「GO!」，SS 已啟動）：全自動、半自動（`lit_tap`）都**絕不點**（再點會取消）。
    - hud 說輪到的是別格：這一格的 hud SS 判斷不採用（當看不清楚），armed 照樣擋。
    - `stage1`：hud ok1／ok2 → 放；none → 不放；看不清楚（None）或 hud 關掉 → 下面「OK 亮」的舊規則（文字＋圖形）。
    - `stage2`：只在 hud **連續兩張**（不同截圖、相隔 `STAGE2_GAP_S` 0.25～`STAGE2_MAX_GAP_S` 1.5 秒、同一個 `eyes.turn_id`）這一格都是 ok2 才放；兩張 ok1／ok2 互換（黃色閃光會讓白字 OK 被看成 ok2）不放；看不清楚或 hud 關掉 → 不放（舊規則分不出段數），日誌寫原因。前後兩張的紀錄由 `Eyes.see` 呼叫 `ss.note` 記。
      - 閃光（同一張 ≥`FLASH_MIN_SLOTS` 格 ok1→ok2）：那一張起 `FLASH_TAINT_S` 1 秒內不算；那幾格之後每一張都還是 ok2 就一路延長，最多到閃光後 `FLASH_CHAIN_S` 6 秒（長閃屏，2026-12-15）；配對的**前後兩張**都要在閃光期間之外。這兩條（長閃屏延長、上一張在閃光期間不配對）在 `ss._confirm`，單人、連線 `farm_coop`、刷羈絆 `farm_bond` 的 stage2 都適用。代價：兩格真的同時從 1 段變 2 段（被當成閃光）時，那一輪多半不放。
    - **單人 loop 算路線前多拍確認**（`ss.confirm`，2026-12-15）：iPhone 8「截圖 0.97＋OCR 0.28＋看盤」常超過 1.5 秒，前後兩張自然截圖就配不上；`hold` 的多看一張還要再算一次路線，更配不上（離線重播：stage2 從沒放過）。所以 `loop` 在算路線之前（輪到自己、不是重拉、不是半自動、看得到自己的球）呼叫 `ss.confirm`：這一張這一格是 ok2、還沒確認時，馬上用 `dev.glance`（不動 `last_png`，逾時 `CONFIRM_TIMEOUT_S` 3 秒）多拍，同一格同一輪（`eyes.round`）只做一次、最多 `CONFIRM_MAX` 2 張（第一張和上一張太遠就用多拍的兩張配）。多拍的那張：hud 要說輪到的就是這一格（不然當別的回合）；配成功的兩張裡多拍的要再文字辨識一次、是戰鬥畫面。這一張 ok2、但同一回合前面有一張 ok1（互換，可能是只蓋到這一格的閃光）→ 不多拍、這一輪不放（真的 2 段晚一輪放）。`auto` 只認 confirm 當時那一張（`last_png` 指紋相同）；`confirm` 出錯 loop 當成確認不了。確認了 `ss.auto` 對同一張才放；拍失敗／逾時／hud 讀不到／輪到別格／不是戰鬥／armed／回 ok1 → 這一發照常拉、不放 SS，`hold` 也不再擋。只在越獄機（`cheap_look` 且有 `glance`）；主手機、iPad 不多拍（紅線 4）。不需要的回合（stage1／off、hud 不是 ok2、自然截圖已配上）多拍 0 張；還沒算路線、不知道是不是 BOSS，所以 stage2 的小怪波、這一格 ok2 時也會拍。每輪額外時間最多約 2～6.6 秒（2 張 glance 各約 1 秒、最慢各到逾時 3 秒，加配成功時文字辨識約 0.3 秒）。測試：`tools/test_ss_stage2_timing.py`（假時鐘 iPhone 8：修前 0%、修後 100%）。
    - 剛看到 ok2、還沒第二張確認：拉弓前先呼叫 `ss.hold()`，回 True 就這一張先不拉、多看一張（同一格同一回合最多 `STAGE2_HOLD_S` 2 秒，過了照常拉、不放 SS；不點、不截圖；這一格這一輪 `confirm` 做過就回 False）。單人 `loop`、連線 `farm_coop`、刷羈絆 `farm_bond.shoot` 都在 `ss.repeat`／`ss.auto` 前呼叫（重拉時不呼叫）。連線、刷羈絆還沒有 `confirm`，stage2 一樣幾乎確認不到（結果是不放）。
  - 半自動：只在使用者這一發勾了 SS 時放（不看開關、不看 BOSS），OK 亮才點（`ss.lit_tap`，判斷在 `loop.py`）。
  - 「OK 亮」（`ss.lit`，全自動／半自動共用）：文字 NFKC、去掉非文字字元、轉大寫後「OK 開頭且總長 ≤4」（`ss.ok_like`：亮著的 OK 右邊常疊回合數紅圈，OCR 讀成 OK3／OKE／OK！／OK®／OK12）；y 落在 `ok_y` 上下各放寬 `OK_PAD_Y`＝0.008；x 離該格 < `x_tol`。「ON？」這類沒有真實截圖的讀法不收。
  - 文字沒認出時再看圖（`ss.ok_pixel`，2026-12-11）：紅圈壓在 K 上，OCR 會讀成「ONO」「O1」「ON®」「ON2」「◎1」、只讀到紅圈數字或什麼都沒讀到，文字規則不放寬（「O 開頭」會碰到只有倒數紅圈的卡）。改看 `dev.last_png`（items 就是從這張讀的）：這一格 `ss.x` 往左 0.06～往右 0.08、`ok_y` 上緣往上 0.03～下緣往下 0.02，縮放成遊戲寬 750、取綠色通道，和白字 OK、黃字 OK 兩張樣板（ss.py 內嵌的 0～9 灰階）做正規化相關，最高分 ≥ `OK_PIX_MIN`＝0.63 算亮。量測：`tools/fixtures`＋`recordings`＋`.debug_captures/bond` 6312 張（iPhone 7／8、iPad、主手機）25248 格，只有倒數紅圈／GO／其他畫面最高 0.561、亮的 OK（白字＋紅圈、黃字星形底、變暗、紅色濾鏡）最低 0.690；整批存成 JPG q85、iPhone 750 圖縮成 375 再存 JPG，判斷都沒有改變（最高 0.583／最低 0.686）。沒有截圖（替身、`last_png` 空）只看文字。靠圖形才亮時點擊日誌寫「文字沒認出，OK 圖形比對 0.xx」，沒亮日誌附分數與門檻。測試：`tools/test_ss_all.py` ⑦（`tools/fixtures/ss_1211/` 逐格看圖標的真實畫面）。
  - 想放卻沒找到亮的格（`want()` 成立）：`auto` 經 `log` 寫一行，列出 SS 列像 OK 的字和這一格範圍內的字（各附 x,y），不會靜靜不放；沒量過的裝置也寫一行。半自動 `lit_tap` 不寫。
  - 來源：main16pm 是 farm_373 實測值；iPhone 7／8、iPad 是 2026-12-07 由 fixture 的 OCR 量的（見 `devices.py` 註解）。iPhone 7（已退役）只有 1 張實圖，沿用 iPhone 8 的值。iPhone XS 沿用 main16pm 的位置，2026-12-16 四格都實點有效（`tools/fixtures/xs_1216/ss_slot*`）；iPhone 8、iPad 2026-12-22 各實機點過第 1 格，其他格沒有逐格驗。
  - `x_tol`：OK 框中心離該格 x 的容許距離，預設 0.10；四台都取 0.035，擋掉 x≈0.50 的對話框 OK。main16pm 是 2026-12-11 由 fixture OCR 量的：卡片 OK 19 張 45 個離該格 x 最大 0.0177（中位數 0.0109，全部偏左），x 0.50 離第 3 格 0.06（舊的 0.10 會誤認）。
  - 同一回合重拉不重複點：這顆這一回合已點過 SS，因為沒射出去而重拉時不再點（`ss.repeat`；再點可能取消已啟動的 SS，沒實機驗證）。「同一回合」的邊界和各腳本的重拉判斷相同：loop 的 `fired_slot`、連線的 `shot_slot`、刷羈絆的 `mem["shot_slot"]`，確定輪到別顆時清掉。
  - BOSS 戰判定 `ss.want`／`ss.ss_boss`（`loop.ss_boss` 是同一個）：畫面 OCR 有 "BOSS" → 是；否則看上方大血條的條種（`boss_hp.label`，不看填色），只有 BOSS 條算，ENEMY 條（中頭目波）、沒有大血條、被蓋住都不算；沒有截圖或該台不在 `boss_hp.LABEL_DEVS` 才看 smart targets 的 `boss=True`。每張圖重新看，不沿用同一波的結果。OK 亮了但不是 BOSS 戰會寫一行日誌（同一輪同一格一次）。
- **敵人攻擊倒數**（`ms/battle/countdown.py`）：`attach_countdowns(a, targets)` 就地寫入每隻敵人的 `cd`（認不出是 None）、`cds`、`urgent`（cd==1）。
  - 顏色：紅＝1、黃＝2、青＝3 以上（兩位數只收 10～19）。只在 iPhone 7／8 驗證過，iPhone XS、主手機、iPad 沒有驗；測試 `tools/test_countdown.py`，圖在 `tools/fixtures/countdown/`。
  - `plan_smart` 對倒數 1 的非 BOSS 怪呼叫 `smart.mark_threats` 設 `weight=2.5`（`THREAT_W`），`planner.plan` 把 `e["weight"]` 乘進該敵人的權重；不影響撞兩隊友那層。
  - 已知限制：數字被球或畫面邊緣擋住就看不到（cd 可能是較大的值）；血條被蓋住的小怪沒有 cd；兩位數的 1 被擋住時 13 會讀成 3。
- **連線 smart**：`farm_coop.py` 傳 `smart=`（`SM.plan_smart(dev, tgt, turn, balls, "", "")`），account、helper 為空字串，球型走關卡 `route.kinds[turn-1]`；SS 照上面「SS」規則放（2026-12-11 起）。
- **關卡優先序**：`smart_rules.priority`（`auto`／`mobs_first`／`boss_first`／`panels_first`／`weakpoint_first`，最後一個見 §6「多弱點同時打」）；沒寫時 `smart.stage_priority` 從 `guide.rules` 原句推導（先踩弱點板→panels_first、清完小怪再→mobs_first、先打 BOSS→boss_first；指定 BOSS 階段、實測紀錄的句子不用，互相衝突回 auto）。權重常數（`THREAT_W`、`MOBS_FIRST_BOSS_W`、`BOSS_FIRST_W`）都是暫定值，沒有實測。
  - 單人（`farm_event`→`loop`）、連線（`farm_coop`）拿的關卡 dict 都是 `event.load_stage`：只帶 `smart_rules`（有寫才帶），**不帶 `guide`**，所以實機上攻略原句推導不會生效（roa／maou／kemono 實際照 auto；要打開得另外決定）。
- **反射球起點在框內**（ONNX 框估大、球貼著 BOSS）：`planner._simulate`、`trace`、`_first_enemy` 一致——方向往外就忽略該框直到離開，往內就當場以最近框邊反彈並算一次命中。
- **收工檢討**（`battle_review`）：至少 10 發、敵人變多比例 ≤10% 才列效果；不能拿來說哪種打法比較好。
- 換預設打法前，要同關、同隊、同台數交錯比較；有過關不代表比較好。

## 5. ONNX 盤面偵測（`ms/battle/detector.py`；2026-12-07 v1、2026-12-08 v2、2026-12-10 v3）

- **模型**：預設 `assets/vision/board_v3.onnx`（YOLO11n，10.67 MB）＋`board_v3.json`（類別、門檻、`unreliable_classes`、`unreliable_on_device`、指標）；`pick_model` 取兩個檔都在的最高版（v3→v2→v1），保留 `board_v2.*`、`board_v1.onnx`（8 類）。執行期只用 onnxruntime、numpy、PIL。
- **12 類（順序以 json 為準）**：v2 的 11 類 `boss enemy weakpoint move_panel warp block mine gravity shield damage_wall heart`＋`ally`（我方球的圓形本體）。輸出座標是 0～1 遊戲座標（x、w 除以 750 寬；y、h 除以圖高）。
- **前處理**：先 `view.load` 成寬 750 的遊戲圖，再 letterbox 到 640（長邊等比縮、灰 114 補邊），和訓練完全一樣，不能直接丟原始截圖；補邊每次推論都重設。
- **開關**：`MS_USE_ONNX`（預設 1；`0` 全關，每次呼叫都重讀）；`MS_BOARD_MODEL=v1／v2／v3`（預設最高可用版；指定的那版檔案不齊就照預設順序退回）。`view.targets()` 只在「該關沒有 BOSS 樣板檔」時才加入 ONNX BOSS，有樣板的關卡行為不變。
  - 採用：信心 ≥0.50 直接用；0.30～0.50 要有上方紫色大血條；框裡有小血條的不算。碰撞半寬 ＝ `ONNX_BOSS_K`（0.55）×（框半寬＋框半高）／2。
- **耗時**：v3 與 v2 同架構同輸入，推論耗時相同（12/10 閒置時純 onnxruntime 單幀中位數兩者皆 17.2 ms；高負載下皆 33 ms；`detect()` 含前處理與 NMS 約 21 ms，M4、CPU 4 執行緒）。
- **v3 基線**（資料集 959 張，train 739／val 220；iphone8 450、main16pm 182、ipad 150、iphone7 156；新圖 230 張來自 12/9–12/10 聖夜之王／聖誕女王四台與刷羈絆；Gemini 自動標註 prompt v6，10 張 main16pm 因 Gemini 月花費上限未標；12/10 的 13 次「找不到自己的球」所在的 12 個房間整組放 val，`ml_work/dataset_v3/holdout_groups.json`）：
  - 同一工具同一標準答案（`tools/vision/eval_onnx_v3.py`）v2→v3 AP50：boss 0.969→0.966、enemy 0.968→0.984、weakpoint 0.922→0.947、warp 0.888→0.899、block 0.914→0.941、gravity 0.796→0.852、shield 0.881→0.924、heart 0.895→0.899；新可用 mine 0→0.995（255 框／5 場次／4 台）、damage_wall 0→0.976（118 框／10 場次／4 台）、ally ―→0.984（839 框，P 0.978、R 0.960）。ultralytics val mAP50 全類 0.938。
  - 各裝置 mAP50（11 共同類）：ipad 0.863、iphone7 0.978、iphone8 0.960、main16pm 0.675（main16pm val 只有 28 張）。
  - 完整數字看 `assets/vision/board_v3.json`、`ml_work/metrics_v3.json`。
- **不可靠類別**：全域只剩 `move_panel`（val 3 框）；`unreliable_on_device`：iPad 的 `warp`（v3 iPad val 15 框、1 場次、AP50 0.38）。`damage_wall`、`mine` 在 v3 正式解除不可靠。不可靠類別預設不放進 `by_class`（`BoardDetections.unreliable` 要 `include_unreliable=True` 才有）；`usable_in`／`class_usable` 查這兩張表。
- **v3 類別定義**：`mine`＝綠色齒輪獨眼（聖誕女王、部分羈絆關、訓練關的孤立深色尖刺球）；繞在我方球旁的灰色小刺球（已撿到的地雷）不標；`gravity` 含帶電火花的藍白外框圈；`damage_wall` 是沿牆的長條（火／光／黃白）。已知標註不一致：聖誕女王的灰色機器人有時標 shield 有時標 enemy。
- **已知限制**：
  - 標註是 Gemini 自動標註，沒有人工逐框校正；指標是對自動標註的一致度，不等於真實準度。
  - 新聖誕圖除 holdout 房間外都在 train，xmas 評測偏樂觀；`mine` 的 val 只有 5 個場次（多為聖誕女王）。
  - BOSS 框是整張立繪，碰撞半寬用係數 0.55 估，誤差約 29 u。
  - 盾牌只有 iPhone 8 一張實圖（`tools/fixtures/smart_1207/200037_002_before.jpg`）驗證；`move_panel` 沒有可信實測；傷害壁、地雷：2026-12-10 iPhone 8 `xmas_queen` 實機 1 場（過關，5 發）出手前畫面兩段光屬傷害壁、7～8 個地雷都框對；扣分效果只有離線評估（§6）。
  - **v3 門檻檢查**（一輪，v3 val、引擎門檻）：boss／enemy／weakpoint／warp／gravity／shield 在同門檻下 v3 ≥ v2；mine @0.45 P 0.992／R 0.988、damage_wall @0.45 P 0.924／R 0.932。**退步**：heart @0.45 R 0.947→0.711（P 0.692→0.900；iPad 10/10→5/10，降門檻也補不回，最多 0.842）、block @0.50 R 0.885→0.769（只 26 框，樣本少）。門檻沒改；殘血吃愛心（§6）在 v3 下較少觸發，要補愛心資料重訓。
  - 書庫陷阱關「極」難度友情技常 1 發清場，敵人來不及放陷阱，所以另開收圖模式（`ms/battle/collect.py`，拖回合）。iPad `warp` 仍無可信實測。
- **重訓（v3）**：`python3 tools/vision/build_dataset.py --version v3`（會重選圖，平常只跑 convert）→ `python3 tools/vision/auto_label_gemini.py label --version v3`（花 API 費用）→ `python3 tools/vision/auto_label_gemini.py convert --version v3` → `.venv-ml/bin/python tools/vision/train_yolo.py --version v3` → `python3 tools/vision/eval_onnx_v3.py --onnx A B --by-device`；QA 工具 `tools/vision/ally_qa_v3.py`、`tools/vision/audit_v3.py`。`.venv-ml/`、`ml_work/`、`.env` 都不進版控。

## 6. 智慧戰術 `aim="smart"`（2026-12-07，`ms/battle/smart.py`）

每發看當下那張截圖決定打法，純計算、不碰手機；`tactics.AIMS` 含 `smart`（`AIM_NAME`＝智慧戰術），指揮艙 `/api/stage_aim` 接受（`validate_stage_aim`）。只用在量過牆的裝置，只接在單人主迴圈（`loop.py`）。
- **盤面來源**：`terrain.find_universal`＝固定盤面（洞、方塊）＋ONNX 通用地形（重力護罩、弱點；沒認出固定盤面時才補 ONNX 的洞、方塊）。v2／v3 新鍵 `shields`（盾牌，反射球的障礙物）、`hearts`（愛心）、`damage_walls`（傷害壁，v3 起可信；同一面牆重疊或相距 ≤`DW_MERGE_U` 10u 的框合成一段）、`mines`（地雷，v3 新；`ONNX_MINE_MIN` 0.45，r＝框半寬、半高平均，不看離我方球多近）；`move_panels` 在 v2／v3 下一律是空的（不可靠類別）。
  - **傷害壁補牆 `terrain.complete_walls`（2026-12-13）**：上、下牆的框位置對、信心卻常只有 0.06～0.45（BOSS 血條和球遮住），直接降門檻會收進雪簷假框（到 0.18）。至少一面過 0.45 時，拿它的顏色當參考去量其他牆邊：沿牆 ≥`DW_BAND_MIN` 0.42 看得到、而且比再往場內的地板高 ≥`DW_BAND_EDGE` 0.15，就補一整面（多 `src="color"`）；框蓋到 ≥`DW_FULL_MIN` 0.6 的補成整面。參考牆的框中心要在牆面裡側（≥`DW_REF_IN_U` 0u；正常 17.0～40.4u，轉場滑出畫面的 −13.9～−30.9u），在外側的那段標 `off=true`、不當參考，沒有別的參考就不補。**一面都沒過門檻時完全不動**（四台與其他關卡、ONNX 沒認到傷害壁的 950 張輸出逐字相同）。不做跨張記憶。
    - 逐面標註（xmas_queen／king 四台，`tools/fixtures/damage_walls_1213/labels.json`）：調參 126 張召回 0.835→0.996、精確率 1.000→1.000；驗證 90 張（參數定案後才標，`DW_BAND_EDGE` 是之後才加、沒用驗證組選）0.824→0.994、1.000→1.000。牆的 lo／hi 涵蓋球碰得到的整面：驗證組 126/145→175/175。每張約 +1.5 ms。
    - 限制：ONNX 一面都沒認到時補不了；奶油色地毯貼著光屬火牆、血條還在縮放動畫時會漏；xmas 以外只有 1 張有傷害壁的圖驗過；真的只有一段（不是整面）的傷害壁，蓋到 60% 以上會被補滿。
  - 重力護罩半徑上限 `GRAVITY_MAX_R`＝310 u（`terrain.py`，r＝框半寬、半高平均）：超過的 gravity 框丟掉。依據：真實圈 v2 最大 267.6、v1 最大 280.7；BOSS 招式特效的白色大圓（`bond/20261104-224806/iphone8/162.png`）v2 信心 0.849、r 336.9。r≈283 的特效圓（信心 0.749）和真實圈分不開，不擋；大圈只來自訓練冒險 BOSS 與 kemono 等少數關。
  - 弱點門檻依模型（`ONNX_WEAKPOINT_MIN_BY_MODEL`）：v1 0.30（`ONNX_WEAKPOINT_MIN`，12/7 由 0.45 下調：val 93 張 R 0.819→0.875、P 1.000→0.955）、v2 0.50。
    另要中心落在 ONNX boss／enemy 框（信心 ≥`WP_HOST_MIN` 0.30）外擴 `WP_HOST_PAD` 20u 內；現有資料擋掉 0 個，是新關卡的保險。
  - `balls`（`smart.scene`／`plan_smart` 會傳這一回合的球位）：離我方球心 <`WARP_BALL_D` 45u 且信心 <`WARP_BALL_CONF` 0.72 的 ONNX warp 是球身上的紫色特效，不當傳送洞；不傳時行為不變。`planner.plan` 把重力圈（圈內路程以 `GRAV_DRAG`＝2.5 倍扣）和弱點（球心進 `WP_R`＝45 u 內算命中一次，`wp_hits`）算進去。有 `gravity`／`warp`／`block` 能力的球無視對應地形。
- **反射球的弱點側命中**：反射球撞 BOSS 框的瞬間，球心離弱點 ≤ `WP_R`＋`BALL_R`（85 u）算一次 `wp_hits`（和「球心進 `WP_R`」同一段只算一次）；貫通球仍是球心進 `WP_R` 才算；球只從弱點附近路過、沒撞 BOSS 不算。
- **v2 戰術（2026-12-08）**：
  - 盾牌（信心 ≥`ONNX_SHIELD_MIN` 0.45）：`planner` 算進反射球的反彈（貫通穿過），`why` 註明；框沒校準、盾被打掉也當成還在。主手機／iPad 的 `smart.targets_in` 會用 ONNX 補血條找不全的小怪，但盾牌框裡的不算小怪。
  - 殘血吃愛心 `heal_heart`（`hp.read` 讀 HP 條，`hp.LOW`＝0.35；愛心 ≥`ONNX_HEART_MIN` 0.45、`HEART_W`＝4、吃到機率 ≥`HEART_REACH_MIN` 0.6、標稱線要吃到）：HP 確定 <35% 且看得到愛心才最先試，`why` 寫「殘血優先吃愛心補血」；HP 看不清楚（None）時完全照舊。HP 條只在 iPhone 7／8、main16pm 驗證過。v3 的愛心召回率退步（R 0.947→0.711，見 §5 已知限制），這條在 v3 下較少觸發。
  - 愛心板（方形發光愛心板，2026-12-10）：`terrain.find_heart_panels` 樣板比對（NCC 門檻 0.80＝`terrain.HEART_PANEL_MIN`；樣板 `assets/terrain/heart_panel_w750.npz`，`tools/build_heart_panel_template.py` 重建），結果併進 `land["hearts"]`，`kind="panel"`；ONNX 的 warp／block 框落在愛心板上不再當洞／方塊；`heal_heart` 在 HP 確定（`hp_sure`）且 ratio < `HEAL_PANEL_LOW` 0.45 時對愛心板也觸發，一般愛心仍用 `hp.LOW` 0.35；board_v3 的 heart 類不偵測愛心板。驗證：其他關卡去重後 3562 張 0 誤報；今晚可見的 78 個愛心板抓到 70 個（漏的被球擋住）。`tools/test_heart_panel.py`。
  - 更正：`tools/fixtures/event_santathese_1210/21_main16pm_hp34_misread` 不是誤讀，畫面上的數字是 34780/104232＝33.4%，`hp.read` 讀 0.338 是對的；下一回合滿血是回合間補血。
  - **未驗證**：iPad 的殘血判斷（硬碟上沒有 iPad 半血以下的戰鬥截圖，一律未知、不觸發）；v2／v3 下的 `move_panel`。盾牌、愛心路線只有離線截圖與合成輸入測過，**沒有實機驗證**；main16pm 的 `plan_smart` 同樣只離線；iPad 2026-12-08 書庫 `lib_warp`（極）實機 1 場過關（過關不代表路線準）。
- **地形對策表 `planner.terrain_policy(skills)`（2026-12-11）**：每種地形對這顆球是 hazard／ignore／damage_buff／speed_buff，模擬（`_simulate`、`trace`、`combo`）只查這張表；`plan` 和 `smart.nominal` 共用 `planner.sim_inputs`。
  | 地形 | hazard（沒能力） | ignore | damage_buff／speed_buff |
  |---|---|---|---|
  | 重力圈 `gravity` | 圈內路程 ×`GRAV_DRAG` 扣 | `gravity` | `super_gravity`：不減速，每發第一次從外面進圈剩下路程 ×`SUPER_GRAV_DIST_MULT` 1.35（一發一次；`trace` 畫的線也放大） |
  | 傷害壁 `damage_wall` | 每撞一次 −`DW_PENALTY` | `dw` | `super_dw`：不扣分；碰到任一段之前打敵人照常，碰過之後每下敵人／BOSS ×`SUPER_DW_MULT` 1.3（弱點命中另加同倍數的分） |
  | 地雷 `mine` | 每踩一個 −`MINE_PENALTY`（最多 `MINE_CAP`） | `fly` | `ms`：沿路撿起存著（`carried` 開場 0、最多 `MS_MAX` 4），之後打到敵人／BOSS 有存貨就用 1 個、那一下 ×`MS_HIT_MULT` 1.6；打完最後一下才撿的只給 `MS_STORE_BONUS` 0.05／個（只給有打到敵人的線）。`super_ms`：開場就 4 個，撿到補滿 |
  | 傳送洞 `warp` | 到洞口為止 | `warp`、`super_warp` | — |
  | 方塊 `block` | 彈開 | `block` | — |
  | 轉送牆 `transfer_wall` | 到牆為止 | `wall`、`super_wall` | — |
  | 減速壁 `decel` | 沒偵測、沒模擬 | `decel` | `super_decel`（保留，同超反重力公式） |
  - 順序：`_simulate` 每一段先算段內撿到的地雷、段尾才撞敵人；撞牆（傷害壁）和撞敵人不會在同一段，所以「先撿／先蹭再打」的順序自然成立。增傷只乘在加權命中（`plan` 的 `avg`）上，碰撞次數不變，門檻（次數）不受影響。
  - 增益型和無視型同時有（例如飛行＋掃雷）時增益優先（暫定）。倍數 `MS_HIT_MULT`／`SUPER_DW_MULT`／`SUPER_GRAV_DIST_MULT`／`MS_STORE_BONUS` 都是**暫定、沒有實測**，不要拿來循環調參。
  - 結果多 `ms_buff_hits`／`mines_picked`、`sdw_hits`／`sdw_touch`、`grav_boost`（有對應增益才有）；`nominal` 多 `ms_buff`／`ms_picked`、`sdw_on`／`sdw_buff`。`smart` 的 `why` 在標稱線真的用上時標「掃雷增傷」「超反傷先蹭牆」「超反重加速」。沒有增益型能力的球輸出逐位元不變（`tools/fixtures/terrain_policy_1211/head_decide.json` 是改動前的真圖輸出）。
  - 測試 `tools/test_terrain_policy.py`（表、順序、`route.skills`、真圖 6 種能力比較；離線，**沒有實機驗證**）。
- **傷害壁血量預算（2026-12-13；關卡檔有 `dw_damage`＝沒有反傷害壁的球每撞一次扣多少血才啟用，目前只有 `xmas_queen` 20000）**：
  - 撞幾次另外用長球程估：`planner.dw_table`（360 個整數角度、`DW_LONG_U` 5000u、球型未知兩種各半、前後 1 度一起算）→ 平均次數、p75、扣光血的機率、扣血比例。`PATHS`／`PATH_U`（1650u）不變，打怪命中、地雷、停點照舊。校準：`xmas_queen` 第 2、3 顆 8 發實際掉血，平均誤差貫通 0.41、反射 0.89 次（1650u 是 1.88／2.01、嚴重低估）；同一批資料定值與量誤差，4 發只知道「至少幾次」。
    - 上面 8 發的盤面有 4 發漏了一面牆。牆補齊再加 20261213-234007 的 3 發（共 11 發）後，平均誤差貫通 1.21、反射 1.39 次；掃 1500～6000u 仍是 5000u 最小，所以沒改。偏差不是單純長短問題：直上直下的線高估（269°、90°、270° 實際 1、0、0 次，估 1.5～3 次），301° 低估（≥5 次，估 4.0～4.2）。
  - p75 × `dw_damage` ≥ 現有血量的方向每一層都不用；其餘扣「平均扣血比例 × `DW_LOSS_W` 15」分（取代 `DW_PENALTY`，滿血撞 1 次＝3 分）。撞兩隊友那層也看整條長球程：不能比全方向撞最少的多扣超過 `COMBO_DW_SLACK` 10% 現有血量。各層原本的門檻不變。
  - 都沒有線時走 `dw_safe`（不退回 tactics 的最近隊友／最近敵人）：碰敵人機率 ≥80% 的線 → 瞄每顆隊友、每隻敵人前後 5 度裡撞最少的 → 全部都可能扣光血時挑扣光機率最低、仍碰得到目標的，`why` 寫明。單人、連線都從 `smart.plan_smart` 進來，同一套。
  - 血量（`hp.now`）：這張全文辨識結果的 HP 數字（不多做文字辨識）→ 血條比例 → 這一場最近一次可靠的數字 → 血條下限 52% → 當作剩一半。數字要過檢查：不大於上限、和血條差 ≤5%、不是上一次數字少一位；血條讀不到時，掉到上一次一半以下要連續兩張一樣才收；讀到 0 就忘掉之前的。每張戰鬥畫面都記，數字變了才讀血條核對。殘血吃愛心的判斷照舊只看 `hp.read`。
  - 紀錄 `route` 多 `dw_long`（平均次數）、`dw_p75`、`dw_dmg`（p75 的傷害）、`dw_die`、`hp_now`、`hp_src`。
  - 離線重播 8 發（另一組亂數、兩種球型平均）：撞壁 3.31→2.36 次（舊程式 3.13）、扣光血機率 38%→16%、碰敵人 ≥80% 的發數 8→8。沒有減半：兩面牆是傷害壁的盤面，碰得到敵人的方向最少也要 2.3～3.5 次。`decide` 平均 736→1282 ms。**沒有實機驗證**。測試 `tools/test_dw_budget.py`。
  - 沒有 `dw_damage`、盤面沒有傷害壁、球有 `dw`／`super_dw`：整段不跑，照下一條；沒有 `dw_damage` 而有會扣血的傷害壁時，無解退路另有一條例外（見「無解退路」）。
- **傷害壁／地雷扣分（2026-12-10，v3；沒有血量預算時；只軟扣分、不改路線、不擋線）**：
  - 傷害壁：沒有 `dw` 的球每撞一次扣 `DW_PENALTY` 3.0；地雷：球心離地雷中心 ≤`BALL_R`＋地雷半徑算踩到，每條路每個地雷最多一次，沒有 `mine`／`fly` 的球每踩一個扣 `MINE_PENALTY` 1.0、一條路最多算 `MINE_CAP` 4 個；起點就碰到的地雷不算。結果多 `dw_hits`、`mine_hits`、`gain`（扣分前分數）。
  - 過濾 `v <= 0` 看 `gain`，所以滿場地雷／傷害壁不會讓有解變無解。
  - smart 退路（`smart.layer`）：扣分後 `PLAN_TOP` 內沒有任何候選過門檻，就拿掉 `damage_walls`、`mines` 再找一次，`why` 寫「…扣分後沒有能用的線，這一層改用不扣分的選線」；沒有要扣分的傷害壁／地雷時不多跑。
  - 撞兩隊友那層（`planner.combo`，2026-12-11 起）：不扣分、只排序——在「前後 1 度都穩定撞到 ≥2 顆」的候選之間，鍵是（撞不撞沒有對應能力的傷害壁 → 撞幾顆隊友 → 傷害壁／地雷扣分 → 離碰不到多遠 → 撿到的增益（掃雷撿雷數、超反傷害壁有沒有先蹭牆）→ 越早撞到越好），看的是算隊友那段路線；某一層的最好候選都會撞傷害壁就換下一層，全部都撞就不給（`why` 寫原因；`walled_out` 給了清單就交出每層被否決的最好候選），交給後面的清怪／BOSS 層。結果多 `dw_touch`／`mine_touch`／`buff_pick`（盤面有要看的地形才有）。真圖例：聖夜之王小怪波第 1 顆原本 196°（撞 3 顆、先撞下牆傷害壁）→ 0°（撞 2 顆、不碰傷害壁）。`tactics.plan_combo`（aim＝combo、友情試打）用的 `TR.find` 盤面沒有地雷／傷害壁，不受影響。
  - 離線評估（`tools/eval_trap_plan.py`，279 張 12/9–12/10 xmas、v3，非獨立）：無解率 4.3%→3.2%、平均撞傷害壁 0.98→0.77（−21%）、踩雷 1.01→0.94（queen 2.22→2.06，−7%，未達 10% KPI）、有解變無解 0；`decide` 耗時 queen 平均 405→585 ms。**沒有實機驗證**，`MINE_PENALTY`／`MINE_CAP`／`DW_PENALTY` 都是暫定值。
- **每發單次 ONNX**：`smart.scene()` 只呼叫一次 `view.detect_board(a, smart.det_conf())`，同一份結果給 `view.targets(..., det=)`（BOSS）和 `terrain.find_universal(..., det=)`；`MS_USE_ONNX=0` 為 0 次。
- **四種情境（mode）**（關卡 `weakpoint_first` 時另見下方「多弱點同時打」）
  - 小怪波（沒 BOSS）：`combo`（撞 ≥2 隊友）→ `clear_balance`（清怪＋帶隊友）→ 無解。
  - BOSS＋貫通：`pierce_weakpoint`（穿弱點）→ `pierce_boss`（打 BOSS 本體）→ `combo` → 無解。
  - BOSS＋反射：`bounce_pin`（卡 BOSS，`target` 指向 BOSS）→ `combo` → 無解；沒有穩健卡點就不硬賭針孔反射；把小怪打很多下不算卡點。
  - BOSS＋球型未知：`combo` → `unknown_balance`（貫通、反射兩半各自要過門檻）→ 無解；小怪波球型未知也是 `combo` → `clear_balance`（兩半各自過門檻）。
  - `plan` 來的路線（`clear_balance`／`pierce_*`／`bounce_pin`／`unknown_balance`）畫出的 path 若退化（總長 < `PATH_MIN_U`＝160 u，或 4 段以上且每段平均 < `BALL_R`）就不採用、換下一個候選（`smart.degenerate()`／`path_len()`）；球型未知時畫反射的路線。
  - **標稱線一致性**：選中的方向零誤差沿畫出的 `path` 重跑 `planner._simulate`（`smart.nominal()`，路程＝畫出的線長＋`NOMINAL_SLACK_U`），必須真的碰到 `why` 主張的目標——`unknown_balance`／`pierce_boss` 碰任一 BOSS、`bounce_pin` 碰卡點那隻 BOSS、`pierce_weakpoint` 球心進 `WP_R`、`clear_balance` 碰任一敵人；球型未知時貫通、反射兩條都要成立。不成立換下一候選（誤差平均夠、但畫出的線打不到的方向不用）。
  - 通過的結果多 `nominal={claim, by_kind}`（`combo` 沒有）；`why` 寫明標稱線碰幾下。2026-12-07 前 a01 第 2 顆的 54° 反射標稱線 0 下碰 BOSS，現在改選 329°。
- **ONNX BOSS 框大小不確定度**：沒有錄影校準 `hit` 的 ONNX BOSS（`planner.loose_box`），`plan` 的穩健性擾動用 `NOISE["r_onnx"]`＝25u 半徑雜訊（其他敵人 8u；亂數不變，沒有 ONNX BOSS 時結果逐位元相同；`nominal` 零誤差不受影響）。依據：12/7 錄影 BOSS 實際半寬比估計大 20～35u。12/7 實機 19 發重播：第 1 場第 7 發卡點否決（改走安全退路）、第 2 場第 2 發改選 208°，第 2 場第 5、6 發卡點保留（`p25_boss` 3→2、6→6；第 5 發要靠新認到的弱點，只開 `r_onnx` 時會改選 160°）。
- **門檻（暫定、沒實測，常數在 `smart.py` 開頭）**：`WP_PIERCE_MIN`＝0.6（弱點命中）；`PIN_HITS_MIN`＝2.5（同一隻命中）／`PIN_WP_MIN`＝0.7（弱點命中）二選一，且 `PIN_REACH_MIN`＝0.8；卡點另要平均碰 BOSS `PIN_BOSS_MIN`＝2.0 次、最差四分之一（`plan(robust=True)` 的 `p25_boss`）≥ `PIN_P25_BOSS_MIN`＝2.0；`BOSS_HITS_MIN`＝1.0、`BOSS_REACH_MIN`＝0.8；`CLEAR_HITS_MIN`＝1.0、`CLEAR_REACH_MIN`＝0.8，清怪線的 `p25_hits` ≥ `CLEAR_P25_HITS_MIN`＝1.0。`robust=True` 才多回 `p25_*`、`best_boss`、`best_boss_hits`（球型未知另有 `by_kind`），預設 `False` 輸出不變。
- **無解退路**：回 `(None, 原因)`，`tactics.choose` 走既有安全退路（最近隊友 → 最近敵人 → 不射；有傷害壁血量預算時先走 `dw_safe`）；沒量過牆、看不到自己的球、方向或結果不是有限數也一樣。不輪流角度、不盲射。
  - **例外（沒有 `dw_damage`、盤面有會扣血的傷害壁）**：撞兩隊友的線因撞傷害壁被否決，而「最近隊友」的標稱線撞得**更多次**時，保留被否決裡撞最少的那條（mode `combo`，`why` 寫兩邊次數）；一樣多或較少照舊撞最近隊友。次數一律數整條標稱線（`smart.nominal` 的 `dw`；球型未知＝反射、貫通相加），不用只數開頭 700u 的 `dw_touch`。重播 520 發（12/9～12/14 聖誕三關）只有聖夜之王 3 發改變，**沒有實機驗證**。
- **ONNX BOSS 路線評測**（`tools/eval_onnx_route.py`，300 發／63 場 iPhone 8 書庫無陷阱錄影）：
  - 受影響的反射球 154 發／50 場。600u 吻合度 `MS_USE_ONNX=0` 52.8% → `=1` 57.2%（依場次重抽 95% 信賴區間 +0.76～+8.30 個百分點）；300u 67.8% → 70.8%。
  - 無樣板 BOSS 首撞命中：嚴格 0/7 → 5/7、寬鬆 0/22 → 15/22。
  - `ONNX_BOSS_K` 掃描 0.45～0.65：沒有任何值在兩半一致且顯著優於 0.55，維持 0.55。
  - 限制：只有單一裝置、單一關卡；0.55 本來就是用同一批錄影校準的，不是獨立驗證。
- **已知限制**
  - 反射球的 `wp_hits` 多半是 0（弱點在敵人框裡太深，球心停在框外 `BALL_R`），反射卡點主要靠「同一隻命中次數」。
  - 重力圈只有合成資料驗證路程扣減（真實 kemono 圖偵測得到圈，但沒對照錄影）；移動板偵測到了也沒模擬，只在 `why` 註明。
  - 門檻與權重都是暫定值，沒有實機驗證；不要把它們當成已調準。
  - 刷羈絆還沒接 smart（`tactics.choose` 沒給 `smart` 就退回最近隊友）。
  - 抽檢：`python3 tools/smart_preview.py` 產 `.debug_captures/vision_audit/smart_preview.jpg`（12 格）；曾看到反射卡點是「球貼著 BOSS／牆來回彈」的窄軌跡，貼牆處對位置誤差很敏感（現在卡點須同時過 `p25_boss` 門檻，仍是模擬、沒實機驗證）。 Milestone 5 另有 `python3 tools/vision/milestone5_preview.py` 產 `milestone5_preview.jpg`（三台各 4 格：11 類框＋路線＋why）。
- **多弱點同時打 `weakpoint_first`（2026-12-10；只由關卡檔 `smart_rules.priority` 打開，攻略原句推不出；2026-12-10 實機 1 場，見本小節末）**：
  - `planner.plan(wp_all_enemies=True)`（`_simulate`、`smart.nominal` 同一個參數；預設關＝輸出逐位元不變、沒有新鍵）：反射球撞「任何」敵人的瞬間，球心離「這隻的弱點」≤ `WP_R`＋`BALL_R` 算一次 `wp_hits`（同一段和「球心進 `WP_R`」只算一次；BOSS 照舊看所有弱點）；貫通仍只算球心進 `WP_R`。
  - 弱點→宿主（`planner.wp_hosts`）：用沒加誤差的碰撞框，離框邊（框內＝0）≤ `WP_HOST_PAD_U`＝40u 的裡面取最近的（一樣近取離框中心近的）；都不夠近＝沒有宿主，只算進 `WP_R`。40＝terrain 的 `WP_HOST_PAD` 20u＋ONNX 框比 planner 小怪框大約 20u。
  - 結果多 `distinct_wp`（平均碰到幾個不同弱點，進圈或弱點側都算）、`distinct_enemies`（平均碰到幾隻不同敵人）；`robust=True` 再多 `p25_distinct_wp`／`p25_distinct_enemies`。
  - `FOCUS["multi_wp"]`＝enemy 1.0、boss 2.0、repeat 0.3、ally 0.8、wp 0.5、`dwp` 3.0（每個不同弱點）、`de` 1.0（每隻不同敵人，另加在 enemy 上）；**暫定、未實測**。
  - 小怪波、球型已知、看得到弱點：`multi_wp`（門檻 `MWP_MULTI_MIN`＝1.5（看到 ≥2 個弱點；只看到 1 個用 `MWP_SINGLE_MIN`＝0.7）、`p25_distinct_wp` ≥ `MWP_P25_MIN`＝1、碰到敵人機率 ≥0.8；標稱線 claim＝`mwp`：零誤差重跑打到 ≥1 個弱點，或碰到 ≥1 隻帶弱點的敵人）；原門檻沒有候選通過時，改用放寬層 `multi_wp`（碰到敵人機率 ≥0.8、`wp_hits` ≥1（`MWP_RELAX_WP_HITS`）、`distinct_wp` ≥1（`MWP_RELAX_DWP`）、`p25_distinct_wp` ≥1，且標稱線一定要真的打到弱點，claim＝`mwp_side`；過原門檻的候選永遠先用；起因：12/10 20:49 main16pm 224° wp 1.58／dwp 1.32 被 `MWP_MULTI_MIN` 1.5 擋下，退回 143° wp 0.18）→ `clear_balance` → `combo` → 無解。貫通也走 `multi_wp`（穿最多不同弱點）。`why` 寫平均與標稱線打到的不同弱點／敵人數。
  - BOSS＋反射：`bounce_pin`（和 auto 完全相同；pin 本來就有弱點權重）→ `combo` → `clear_balance` → 無解。BOSS＋貫通、球型未知、小怪波沒看到弱點：不適用，照 auto（`why` 寫原因）。
  - 已知限制：弱點在小怪正中間時，反射球撞框的球心離弱點 > 85u（小怪框半寬約 54u＋`BALL_R`），弱點側永遠算不到，多半退回 `clear_balance`；只有手動合成盤面測過（`tools/test_weakpoint_first.py`）；`smart_1207`（19 張）、`smart_1208`（12 張）裡的小怪波 ONNX 都沒認到弱點，BOSS 戰有弱點的 18 張中 17 張配到 BOSS（1 張離框太遠＝沒宿主，BOSS 照舊看所有弱點）；`event_santathese_1210` 只有導航畫面，沒有戰鬥截圖。
  - 實機（2026-12-10 20:34，`xmas_santathese` 超究極四台連線，全反射，過關 1 場、6 戰 16 發、約 5 分 20 秒）：BATTLE 2 四隻帶弱點小怪 ONNX 4 個弱點都認到（`tools/fixtures/event_santathese_1210/20_battle2_4wp_iphone8`），iPhone 8 第 1 發走 `multi_wp`（標稱線不同弱點 2、不同敵人 3），一發清完本波；BATTLE 5 iPhone 8 多弱點線不夠穩退回 `clear_balance`。只有 1 場、1 發 `multi_wp`，不能當成打法準度的證據。
- **弱關 BOSS 友情試打**：見第 7 節（只限書庫「極」）。
- **測試**：`tools/test_smart_tactics.py`（真實截圖，不碰手機）、`tools/test_smart_live_1207.py`（12/7 實機 19 張出手前截圖：卡點否決、弱點召回／誤報、球上特效不當洞）；`tools/test_board_v2.py`（v2 模型選擇、盾／愛心／傷害壁、HP 條、主手機／iPad 離線決策）、`tools/test_device_y.py`（y 平移）、`tools/test_weakpoint_first.py`（多弱點同時打、load_stage 帶 smart_rules）；`check_nav.py --fast` 改到 `smart.py`、`terrain.py`、`planner.py`、`tactics.py`、`web_console.py` 會觸發。

## 7. 弱關 BOSS 友情試打（2026-12-08，`ms/battle/friend_trial.py`）

使用者規則：弱關 BOSS 先試友情，再依實測傷害決定。程式說明在模組開頭；測試 `tools/test_friend_trial.py`（圖在 `tools/fixtures/friend_trial_1208/`）。

- **範圍**：書庫關（畫面模組 `ms.screens.library`、關卡 `source="library_sweep"`、`difficulty="極"`）＋`aim="smart"`＋全自動。究極、活動、訓練冒險、半自動、連線、刷羈絆一律不變（`loop.py` 不呼叫、不讀血條、紀錄沒有 `friend` 鍵）。
- **收圖模式優先**：`collect.stall()` 回 pick 的那一發不呼叫試打、不消耗狀態；拖回合（`kind="collect"`）不算試打。stall 回 None 但收圖對本波還沒結束（`collect.wave_open`，唯讀：上限沒用完、HP 沒鎖存、還沒拍夠；例如 BOSS 倒數 1 暫時不拖）也不接手：照原本 smart、不量、不動試打狀態。收圖對本波結束（拍夠／拖滿本波上限／HP 鎖存／整場上限）或 `MS_TRAP_COLLECT` 沒設（或不合法）才開始試。
- **每一波**（loop 換算過的 BATTLE 數字，規則見第 4 節「波次」；和收圖模式共用 `collect.wave_step`：換算過的讀值變大才換波；讀不到 None 不換波、這張也不開始試打）：
  1. 待試：出手前 `boss_hp.read` 讀到 BOSS 條（有層色），而且 `tactics.plan_combo`（`planner.combo`）真的找到撞 ≥2 顆隊友的方向 → 試打（`kind="combo"`，**不放 SS**）。退回「撞最近一顆隊友」不算；找不到就這回合完全照原本 smart（smart 自己選了 `mode=combo` 也一樣，不登記、不量、SS 照原規則）、維持待試、不記無效。
  2. 量傷害：出手前 vs 停球後、敵人還沒動的那一刻（loop 的 end 時刻＝四張卡都回原位，和 `shot_log.settled` 同一張畫面，`measure="end"`）；沒有 end（例如已經輪到別人）就用下一次決策的出手前畫面（`measure="next_turn"`）。
     - 進入下一波、`damage()=layer_change`、停球後畫面完全沒有大血條（`cleared=True`，友情打光一段時都是這樣）、停球後 BOSS 條還在但這一段整條黑（`layer=None`，`via=emptied`）→ 有效。
     - `damage()=ok`：`drop ≥ boss_hp.FRIEND_EFFECTIVE_DROP`（0.216，**暫定**，友情部分扣血 n=0）→ 有效，否則效果差；但出手前剩血已低於門檻時沒打光就量不出夠不夠力 → 未知（照未知規則補試）；這時完全沒扣（`drop ≤ boss_hp.TOL`＝沒碰到 BOSS）仍算效果差。end 已量到、不是 cleared 的結論，之後夾了別的出手也照用。
     - 血條被擋、讀不到、試打那發放了 SS、中間夾了別的出手 → 未知（不當零傷）。`boss_hp` 驗證過 iPhone 7／8、iPad、main16pm（main16pm 只有離線真圖，沒有實機試打）；iPhone XS 不在 `boss_hp.VERIFIED`，讀值一律 None ⇒ 等於不試（XS 只開放看條種 BOSS／ENEMY 給 SS 用：`boss_hp.LABEL_DEVS`）。
     - 防畫面變暗誤判：end 量到 cleared 的，下一次決策若同一波又讀到**同一個層色**，改用那一張重算。
  3. 有效 → 本波有合理友情就繼續用（`phase="follow"`），沒有就 smart；效果差 → 本波照一般 smart、不再試；未知 → 本波最多補試 1 次（共 2 發），之後照一般 smart。同一顆球重拉不重算：loop 以 `fired_slot` 判重拉，中間夾了認不出輪到誰的畫面時 `eyes.turn_id` 會變，所以「同一顆球、之後沒再拉過（`mem["shots"]` 沒變）」也當重拉——回同一發試打（不放 SS）、不量，之前（例如球還沒飛時誤判 all_down）量到的作廢。沿用快取角度前一定核對球還在出手位置（每軸 ≤ `eyes.STILL` 0.012，和 `eyes.still` 判沒動同一個值），球動過就用這一張量、重新決策（紅線 5）。
- **紀錄**：每發 `shots.jsonl` 多 `friend={wave, phase: trial|follow|skip, trial_n, before, layer, after, drop, result, reason, measure, ss, last}`（只在範圍內的 BOSS 波）；日誌寫試打、量到的結果與切換原因。
- **已知限制**：慢裝置停球後的第一張 end 可能已經在敵人行動之後（BOSS 回血會讓扣血量偏少）；門檻暫定；書庫友情部分扣血沒有真實樣本（fixture 的部分扣血借非友情的讀值）；變暗只靠「下一回合同一層色」核對；**沒有實機驗證**。
