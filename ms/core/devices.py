"""
刷羈絆用的裝置層：三台都用「截圖 → Mac 文字辨識」，點擊與辨識同一套座標。

- 越獄 iPhone（iPhone 8）：SSH + msctl（截圖 idevicescreenshot、點擊 ~/bin/touch）。
- 其他（主手機 16 Pro Max、iPad）：iphone-use（各自的 instance）。
  注意：iPad 橫放時 iphone-use 的 phone_elements 座標方向和截圖不同，
  而 phone_tap 用的是截圖座標（2026-11-04 實測），所以這裡不用 phone_elements。

對外一律是「遊戲畫面座標」：x、y 為 0~1，原點在遊戲畫面左上。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from ms import ROOT as HERE
from ms_pilot.core.client import LINK_OFF
MSCTL_DIR = os.path.join(os.path.dirname(os.path.dirname(HERE)), "msctl")
OCR_BIN = os.path.join(MSCTL_DIR, "build", "ocr")
SHOT_DIR = os.path.join(HERE, ".debug_captures", "bond")

# 每台裝置的差異都收在這張表（2026-11-11）。新增裝置只改這裡。座標除了 rect 以外都是「遊戲座標」（0~1）。
#   rect        遊戲畫面在截圖中的範圍（x0, y0, x1, y1，截圖正規化座標）
#   aspect      遊戲畫面 寬/高（像素比），拖曳方向要用它才是真的角度
#   portrait_y  戰鬥畫面底部隊伍列：頭像的 y 範圍
#   name_y      戰鬥畫面底部隊伍列：名字的 y 範圍
#   deck_y      「輪到誰」的偵測帶（輪到的卡會浮起來蓋住橘色條）
#   field       球心到得了的範圍（x0, x1, y0, y1）。量過的裝置才有，沒有就不能自動選路線（量法：tools/score_route.py --fit；
#               主手機、iPad 是把 iPhone 8 的值平移過去：tools/measure_device_fields.py）
#   settle      點完之後等幾秒再看畫面（iphone-use 裝置截圖太密會發燙，不能縮短）
#   ss          SS 卡片上「OK」的 y 範圍、要點的 y、四格的 x（OCR 框中心＝msctl/src/ocr.swift 的 midX/midY，遊戲座標）。
#               iPhone 7／8、iPad 是 2026-12-07 由 fixture 的 OCR 量的（x、tap_y＝濾掉對話框 OK 後的中位數；
#               ok_y＝實測範圍外留約 0.005，下緣收窄到避開同一高度、x＝0.50 的對話框 OK）。點的位置還沒實機點過
#               x_tol＝OK 框中心離該格 x 多遠內才算（可省略，預設 0.10）。iPhone 7／8、iPad 取 0.035：fixtures＋recordings 68 個
#               戰鬥 OK 對 profile x 的最大偏差 0.0107（bond/20261104-224806/iphone8/160 第 1 格），其餘格 ≤0.0063；
#               x≈0.50 的對話框 OK 離最近一格（第 3 格）0.0717～0.072，0.10 只靠 ok_y 擋（ipad 011／012、gacha_signin/raw/125936、
#               recordings/gacha_plan_demo/iphone8/135115 的 y 都離 ok_y 邊緣 ≤0.003）。0.035 對實測偏差留 0.024、對對話框留 0.037
PROFILES = {
    "iphone8": dict(rect=(0.0, 0.0, 1.0, 1.0), aspect=750 / 1334, portrait_y=(0.775, 0.86), name_y=(0.855, 0.90),
                    deck_y=(0.778, 0.780, 0.782), settle=0.6, field=(0.04667, 0.95333, 0.12766, 0.708),
                    # 21 張 32 個 OK：bond/20261104-224806/iphone8/151、152、154～165、167、168、bond/live1204/iphone8_2p_top、
                    # coop/iphone8_battle_ss_ready、training/demo/iphone8/121848|121850|121904；y 0.7976～0.8066
                    # （下緣 0.793 避開 gacha_signin/raw/125936 的對話框 OK y＝0.7916）
                    ss=dict(ok_y=(0.793, 0.811), tap_y=0.805, x=(0.0533, 0.2400, 0.4280, 0.6153), x_tol=0.035)),
    "iphone7": dict(rect=(0.0, 0.0, 1.0, 1.0), aspect=750 / 1334, portrait_y=(0.775, 0.86), name_y=(0.855, 0.90),
                    deck_y=(0.778, 0.780, 0.782), settle=0.6, field=(0.04667, 0.95333, 0.12766, 0.708),
                    # SS：僅 1 張實圖（training/live1119/iphone7_continue_orbs，4 個 OK，y 0.8051～0.8066、x 和 iPhone 8 差 <0.005），
                    # 與 iPhone 8 同版面（750x1334），沿用 iPhone 8 的值（含 x_tol）
                    ss=dict(ok_y=(0.793, 0.811), tap_y=0.805, x=(0.0533, 0.2400, 0.4280, 0.6153), x_tol=0.035),
                    # 追憶書庫列表與橫幅（2026-12-02 A28 錄的 tools/fixtures/library_jb7）：一列 5 個圖示的 x、第一列在難度標頭下多少、
                    # 列距、橫幅關卡名稱的 y 範圍、「詳情」在難度列下多少
                    library=dict(grid_x=(0.131, 0.312, 0.493, 0.675, 0.856), first_dy=0.081, row_dy=0.10,
                                 name_y=(0.37, 0.41), detail_dy=0.015, filter_icon=(0.70, 0.204),
                                 traps={"重力護罩": (0.183, 0.408), "傷害壁": (0.497, 0.409), "傳送": (0.815, 0.408),
                                        "地雷": (0.181, 0.461), "板塊": (0.496, 0.463), "魔法陣": (0.813, 0.462),
                                        "風扇": (0.183, 0.514), "減速壁": (0.497, 0.514), "移轉壁": (0.812, 0.514)},
                                 no_trap=(0.181, 0.583), rarity=(0.151, 0.664), luck=(0.151, 0.738),
                                 diff_dd=(0.471, 0.664), reward_dd=(0.783, 0.664), decide=(0.744, 0.821),
                                 back=(0.087, 0.184),
                                 # 隊伍頁換隊：在角色那一列（「合計HP」下面 dy）橫向滑動，從 x1 滑到 x2＝往下一隊（2026-12-05 iPhone 8 A28 書庫隊伍頁，
                                 # tools/fixtures/library_jb8/team_wrong；兩邊的三角形點了不會換隊，實測過）。方向沒實測過，反了會自動改方向
                                 team_swipe=dict(x1=0.62, x2=0.18, dy=0.116, ms=350))),   # 和 iPhone 8 同尺寸（750x1334）；2026-11-30 兩台連線 10 場，deck_y 判斷輪到誰都正常
    "main16pm": dict(rect=(0.0, 0.0, 1.0, 1.0), aspect=552 / 1200, portrait_y=(0.729, 0.821), name_y=(0.795, 0.825),
                     deck_y=(0.725, 0.7265, 0.728), settle=1.5,         # 16PM 的 BATTLE 在 0.83
                     # field：2026-12-08 由 iPhone 8 的 field 平移（tools/measure_device_fields.py，只讀截圖）。同一場同一秒的 16PM／iPhone 8
                     # 戰鬥畫面（.debug_captures/bond/{main16pm,iphone8}/1203-*、1204-*，tools/fixtures/bond/20261104-224806/）縮成寬 750
                     # 配準背景 64 組：縮放 1、dx 0、dy＝+146.79 u（std 0.40、最大偏差 2.7；ncc≥0.8 的 17 組 +146.83、std 0.02）。
                     # 交叉驗證：血條面板上緣差 +147（turn.BADGE_Y 差 147）；同時間同號球號 y 差中位數 +147.3；開場球號 x 和 iPhone 8 相同
                     # （補 LABEL_DX 後和 0.200/0.399/0.600/0.800 差 ≤0.0013）；79 個球心都在範圍內（上牆最近 5 u）。
                     # 上下牆 317.1～1091.3 u（H＝1630.4 u），左右牆同 iPhone 8（35～715 u）
                     field=(0.04667, 0.95333, 0.19448, 0.66931),
                     # SS（Strike Shot）：卡片上「OK」標記的 y 範圍、要點的 y、四格的 x（farm_373 在主手機實測過的值；
                     # iPhone 7／8、iPad 另外量過，見上面 PROFILES 說明；沒有 ss 的裝置不會自動放，規則見 ms/battle/ss.py）
                     # x_tol 0.035（2026-12-11 由 fixture OCR 量，只讀既有 OCR、沒實機點過）：S.norm 後正好是「OK」、落在 ok_y 的卡片 OK
                     # .vision.json 19 張 45 個（bond/20261104-224806/main16pm/159～161、166～178、bond/main_tip_stamina、
                     # heart_panel_1210/hp_main16pm_10pct、p_main16pm_cluster）離該格 x 最大 0.0177（第 4 格 0.6123）、中位數 0.0109，
                     # 全部偏左（OK 字在卡片左上）；同一批 11/04 當時的 .json OCR 17 張 25 個最大 0.018。y 0.740～0.7517。
                     # 主手機對話框 OK 都在 x≈0.50、y 0.547～0.605／0.921（不在 ok_y），但 x 0.50 離第 3 格只有 0.06，
                     # 舊的預設 0.10 會把它算成第 3 格；0.035 對實測偏差留 0.017、對 x 0.50 留 0.025
                     ss=dict(ok_y=(0.735, 0.757), tap_y=0.747, x=(0.065, 0.250, 0.440, 0.630), x_tol=0.035),
                     library=dict(grid_x=(0.15, 0.33, 0.51, 0.69, 0.86), first_dy=0.065, row_dy=0.082,
                                  name_y=(0.335, 0.375), detail_dy=0.011, filter_icon=(0.73, 0.202),
                                  traps={"重力護罩": (0.181, 0.427), "傷害壁": (0.495, 0.427), "傳送": (0.811, 0.427),
                                         "地雷": (0.181, 0.469), "板塊": (0.495, 0.469), "魔法陣": (0.811, 0.469),
                                         "風扇": (0.181, 0.514), "減速壁": (0.495, 0.513), "移轉壁": (0.811, 0.513)},
                                  no_trap=(0.181, 0.570), rarity=(0.15, 0.635), luck=(0.148, 0.696),
                                  diff_dd=(0.50, 0.635), reward_dd=(0.79, 0.635), decide=(0.743, 0.764),
                                  back=(0.08, 0.22))),   # 書庫：farm_library 量過的值
    "ipad": dict(rect=(0.3025, 0.0334, 0.6975, 1.0), aspect=474 / 810, portrait_y=(0.775, 0.86), name_y=(0.855, 0.90),
                 deck_y=(0.769, 0.770, 0.771), settle=1.5,              # 1200x838 截圖中間 474x810 的直條
                 # field：2026-12-08 由 iPhone 8 的 field 平移（tools/measure_device_fields.py，只讀截圖）。同一場同一秒的 iPad／iPhone 8
                 # 戰鬥畫面（.debug_captures/bond/{ipad,iphone8}/1203-*、1204-*，tools/fixtures/bond/20261104-224806/）縮成寬 750
                 # 配準背景 54 組：dx 0、dy＝−49.31 u（std 0.99、最大偏差 6.8 是開場捲動中的 1203-060627；ncc≥0.8 的 19 組 −49.25、std 0.31）；
                 # 縮放 1.0 為主，約一半的組 1.005 略高（對上下牆影響 ≤2 u）。交叉驗證：血條面板上緣差 −50（turn.BADGE_Y 差 −50）；
                 # 同時間同號球號 y 差中位數 −50.2；開場球號 x 和 iPhone 8 相同（補後差 ≤0.0013）；238 個球心都在範圍內
                 # （左右牆最近 0.5／1.5 u、下牆 3.4 u；上牆沒有球貼著，最近 36 u，只靠配準）。上下牆 121.0～895.2 u（H＝1281.65 u）
                 field=(0.04667, 0.95333, 0.0944, 0.69845),
                 # SS：17 張 32 個 OK（已用 rect 換成遊戲座標）：bond/20261104-224806/ipad/130～135、137～142、144～146、coop/ipad_battle_ss_ready、
                 # training/demo/ipad/121804；y 0.7889～0.8012（下緣 0.787 避開同一資料夾 011／012 的對話框 OK y＝0.784～0.7864）
                 ss=dict(ok_y=(0.787, 0.806), tap_y=0.800, x=(0.0549, 0.2363, 0.4262, 0.6160), x_tol=0.035),
                 # 追憶書庫（2026-12-08 iPad 實機 tools/fixtures/library_ipad/，OCR 已用 rect 換成遊戲座標）：
                 # 圖示格位看 02_library 圖（標頭「黎絕」y 0.478，圖示中心 0.565／0.669）、篩選按鈕是 04_filter 的 OCR 字心
                 # （重力護罩字較長、字心 0.186，按鈕框中心和同欄一樣約 0.181～0.184，用 0.181）、名稱／詳情看 11_banner。
                 # 沒有 team_swipe：iPad 書庫不換隊（隊伍頁名稱不符就停）。沒有陷阱詳情的「?」：遇到要讀陷阱就停
                 library=dict(grid_x=(0.131, 0.312, 0.494, 0.675, 0.854), first_dy=0.085, row_dy=0.102,
                              name_y=(0.35, 0.39), detail_dy=0.016, filter_icon=(0.734, 0.178),
                              traps={"重力護罩": (0.181, 0.389), "傷害壁": (0.494, 0.389), "傳送": (0.810, 0.389),
                                     "地雷": (0.179, 0.444), "板塊": (0.494, 0.444), "魔法陣": (0.812, 0.443),
                                     "風扇": (0.181, 0.500), "減速壁": (0.494, 0.499), "移轉壁": (0.808, 0.500)},
                              no_trap=(0.181, 0.572), rarity=(0.148, 0.654), luck=(0.148, 0.731),
                              diff_dd=(0.468, 0.654), reward_dd=(0.781, 0.654), decide=(0.743, 0.816),
                              back=(0.084, 0.156))),
    # iPhone XS（2026-12-16 取代 iPhone 7 的位置）：越獄、SSH＋msctl；遊戲滿版（沒有黑邊），截圖 1125x2436，縮成寬 750 高 1624，
    # 和 main16pm（約 1630）同一族、不是 iPhone 7／8（1334）。aspect 是螢幕實際比例 375／812 點（不是量的也不是猜的）；
    # 要放在 main16pm 之後：view.y_shift／detector.device_of 用圖高認裝置，取最接近的一台。
    # 戰鬥欄位（portrait_y、name_y、deck_y、ss、settle）還沒用 XS 截圖量過，先照同一族的 main16pm（點擊會照這些位置點，量好前每個用到的地方都要靠畫面文字核對）；
    # library 是 2026-12-16 XS 實機量的（見下面）。
    "iphonexs": dict(rect=(0.0, 0.0, 1.0, 1.0), aspect=375 / 812,
                     portrait_y=(0.729, 0.821), name_y=(0.795, 0.825),   # 沿用 main16pm；2026-12-22 疊在 XS 戰鬥真圖（xs_1216/battle_turn1、ss_slot1_before）上看，頭像框四邊對得上；名字列還沒有 XS 多人真圖
                     deck_y=(0.725, 0.7265, 0.728),                     # 沿用 main16pm（和 16PM 只差 4 u ≈ 0.0025，2026-12-16 配準），還沒在 XS 實點過
                     settle=1.5,                                        # 沿用 main16pm；XS 是越獄機，iPhone 8 用 0.6，之後實測再調
                     # field：2026-12-16 XS 實機戰鬥截圖（A03 訓練冒險 策謀家，縮成寬 750 高 1624）和 main16pm 戰鬥畫面比：血條面板黃線
                     # 上緣 1127／1131、下緣 1396／1401，turn 圓牌最佳 y 1216／1220（四張都 ≥0.90）；主選單配準也是 XS 高 3～4 u。
                     # 所以 XS ＝ main16pm 往上 4 u：上下牆 313.1～1087.3 u（H＝1624）。左右牆同 main16pm。牆的位置是推算，沒有球貼牆驗證
                     field=(0.04667, 0.95333, 0.19280, 0.66952),
                     ss=dict(ok_y=(0.735, 0.757), tap_y=0.747, x=(0.065, 0.250, 0.440, 0.630), x_tol=0.035),  # 沿用 main16pm（和 16PM 只差 4 u ≈ 0.0025，2026-12-16 配準），12/16 實點四格都有效（x 0.065/0.250/0.440/0.630, tap_y 0.747；tools/fixtures/xs_1216/ss_slot*_before／after）
                     # 追憶書庫（2026-12-16 A03 XS 實機量，tools/fixtures/xs_1216/lib_*、team_*）：篩選按鈕／欄位／決定是 lib_filter_panel 的 OCR 字心，
                     # 列表格位與 first_dy／row_dy 看 lib_list 圖示中心，名稱／詳情看 lib_banner，back 實點過會關橫幅（lib_banner_closed；
                     # 主手機的 0.22 在 XS 點了沒反應，lib_banner_back_0p22_noop）。team_swipe：team_3 →（x 0.62→0.18、「合計HP」下 0.094）→
                     # team_4_after_swipe，實滑過；書庫、活動換隊 2026-12-22 都整場跑過（A28）
                     library=dict(grid_x=(0.131, 0.312, 0.494, 0.676, 0.856), first_dy=0.068, row_dy=0.082,
                                  name_y=(0.335, 0.375), detail_dy=0.011, filter_icon=(0.73, 0.202),
                                  traps={"重力護罩": (0.181, 0.426), "傷害壁": (0.497, 0.426), "傳送": (0.813, 0.426),
                                         "地雷": (0.181, 0.469), "板塊": (0.497, 0.469), "魔法陣": (0.813, 0.469),
                                         "風扇": (0.181, 0.513), "減速壁": (0.497, 0.513), "移轉壁": (0.811, 0.513)},
                                  no_trap=(0.181, 0.569), rarity=(0.149, 0.635), luck=(0.149, 0.696),
                                  diff_dd=(0.50, 0.635), reward_dd=(0.79, 0.635), decide=(0.744, 0.764),
                                  back=(0.080, 0.185),
                                  team_swipe=dict(x1=0.62, x2=0.18, dy=0.094, ms=350))),
}
GAME_RECTS = {k: v["rect"] for k, v in PROFILES.items()}

# iPad 直放（2026-12-22）：遊戲直條在直放截圖（838／839x1200）裡的範圍。截圖一律換成橫放規格再存（ipad_landscape），
# 所以只有「送出點擊／拖曳」用得到它，看圖的地方都用 PROFILES["ipad"]["rect"]。
# 量法：12/22 直放實機圖和 12/08 橫放圖（tools/fixtures/library_ipad）同畫面的小塊配準 7 組 2079 塊；用這組值換成遊戲座標後
# 中位數差 0.0004、p95 0.0008。60 塊（2.9%）超過 0.004（最大 0.013）：多半是沿著邊線會滑動的小塊（往旁邊移 2～7 px 還是一樣），位置本來就不準；
# 不會滑動的 1448 塊只有 11 塊超過。寬高比 0.5848～0.5855（橫放 474:810＝0.5852）
IPAD_PORTRAIT_RECT = (0.0955, 0.0334, 0.9050, 1.0)
# 直放存檔的畫布：和橫放（1200x838）同比例、同 rect，但放大到 2148x1500（遊戲直條 848x1450，原圖約 678x1160 的 1.25 倍）。
# 原本縮成橫放的 474x810，書庫難度「極」讀成「楹」或讀不到（2026-12-22 實機，ipad_portrait_1222/07、08）。畫布有兩側黑邊，
# 照直條原尺寸（高 1200）還在邊緣：同一張換個裁法就 12 次只讀到 1 次；高 1300～2700 加雜訊各 12 次都讀到，取 1500（再大只是存檔變慢）。
# 下游都用比例（rect）裁切、縮成寬 750 或固定格數，不看絕對像素（例外：tools/vision 的訓練資料工具用截圖尺寸認裝置，不認得這個尺寸）。
IPAD_CANVAS = (2148, 1500)
IPAD_STRIP = tuple(round(v * n) for v, n in zip(PROFILES["ipad"]["rect"], IPAD_CANVAS * 2))     # 遊戲直條的像素框


def ipad_portrait(img: Any) -> bool:
    """這張 iPad 截圖是不是直放。直的但比例不對（不知道遊戲畫面在哪裡）就丟例外。"""
    W, H = img.size
    if W < H and abs(W / H - 838 / 1200) > 0.01:
        raise RuntimeError(f"iPad 直放截圖的比例不對（{W}x{H}），不知道遊戲畫面在哪裡，停止")
    return W < H


def ipad_landscape(img: Any) -> Any:
    """iPad 直放截圖 → 橫放規格的圖：遊戲直條放大貼在橫放的位置（IPAD_STRIP），兩側全黑。橫放的圖原物件回傳（不轉檔）。"""
    if not ipad_portrait(img):
        return img
    from PIL import Image
    W, H = img.size
    x0, y0, x1, y1 = IPAD_PORTRAIT_RECT
    a, b, c, d = IPAD_STRIP
    out = Image.new("RGB", IPAD_CANVAS)
    out.paste(img.convert("RGB").resize((c - a, d - b), Image.LANCZOS, box=(x0 * W, y0 * H, x1 * W, y1 * H)), (a, b))
    return out

# 聚能（2026-12-11，docs/GAUGE_TIMING_GUIDE.md）：聚能條從手指按下開始循環（週期約 0.55 s，填滿要 0.37～0.47 s、滿格約 0.13 s，
# 按住不放不會鎖在滿格），所以只看「按下到放開」的總時間。每台一個目標 ms（關卡 shot_ms 不再決定聚能，只給不聚能的流程用）。
#   ms    總按壓目標（安全區約 470～500，中心 485）
#   wait  放手（拉弓指令回來）後等幾秒才截那一張驗證圖
#   win   截圖時間落在「拉弓指令回來後」這段秒數內、又沒看到 FANTASTIC，才算失敗；超出就是「看不到」（不當證據）。
#         iPhone 7／8：用手機上記的拍攝時間（~/bin/grab 一張）；放手在指令回來前約 0.03～0.1 s，FANTASTIC 放手後約 0.1～0.7 s 出現
#         → 0.07～0.6。主手機／iPad：截圖指令整段（開始～回來）都要在範圍內；放手在指令回來前 0～0.3 s → 0.1～0.4（實機未校正）
#   auto  自動校正要不要真的套用（預設 False：只寫日誌建議，見 ms/battle/gauge.py）
#   closed_loop  越獄機才有：聚能那一發改用手機上的 ~/bin/gshot（msctl/src/gshot.c）——按住時一直擷取畫面看聚能條、
#         滿格就放；沒有聚能條就照 ms 放；有條但沒看到滿格最多按到 GSHOT_MAX_MS。False＝照舊 touch swipe（開環）。
#         gshot 不在手機上、還沒按下就失敗（nodown／badargs）才退回 touch swipe，日誌另外寫；已經按下的絕不重拉
GAUGE_MS = 485
GAUGE_LIMITS = (460, 510)            # 自動校正、裝置設定的上下限
GSHOT_MOVE_MS = 120                  # gshot：按下後移到終點花多久（要遠早於最快滿格 0.37 s）
GSHOT_MAX_MS = 1300                  # gshot：有聚能條但一直沒看到滿格，最多按到這時候（gshot 本身另有 2000 ms 硬上限）
GAUGE = {"iphone8": dict(ms=GAUGE_MS, wait=0.1, win=(0.07, 0.6), auto=False, closed_loop=True),
         "iphone7": dict(ms=GAUGE_MS, wait=0.1, win=(0.07, 0.6), auto=False, closed_loop=True),
         "main16pm": dict(ms=GAUGE_MS, wait=0.0, win=(0.1, 0.4), auto=False),
         "ipad": dict(ms=GAUGE_MS, wait=0.0, win=(0.1, 0.4), auto=False),
         # XS 是越獄機（驗證圖走 ~/bin/grab、帶手機上的拍攝時間；拉弓走 touch swipe），wait／win 的意義和 iPhone 7／8 一樣，
         # 所以照 iPhone 8 的值，不照 main16pm（main16pm 的 win 是「截圖指令整段」）；12/16 實測驗證圖在指令回來後 0.10～0.46 s，落在 win 內。
         # closed_loop 關：XS 上還沒有 ~/bin/gshot。
         # step_extra_ms（2026-12-16 A03 活動「咒眼 超究極•兵」三場，tools/fixtures/xs_1216/gauge_*）：iPhone 8 的傳 480 在 XS 0/16 滿格——
         # 60fps 錄影看實際按壓≈傳的 ms＋60～80 ms，放手時已經過了滿格（gauge_film_480ms_full_t0442 → _reset_t0570）；傳 400／416／432
         # 共 19/19 滿格。所以每步誤差用 2.65（26 步 ≈ 多 69 ms）：目標 460／485／510 → 傳 400／416／432（25／26／27 步），
         # 2.546～2.775 之間都是這個對應（tools/test_gauge.py）。ms 照 485：target_ms 會夾在 GAUGE_LIMITS 內，寫 416 會被夾成 460
         "iphonexs": dict(ms=GAUGE_MS, wait=0.1, win=(0.07, 0.6), auto=False, step_extra_ms=2.65)}
for _k, _g in GAUGE.items():
    PROFILES[_k]["gauge"] = _g
# 越獄機 ~/bin/touch swipe（msctl/src/touch.c）：按下 → steps＝ms/16 步、每步 msleep(ms/steps)（整數除法）→ 放開，沒有終點停留。
# 實際睡眠＝16×floor(ms/16)；每步另有約 0.1～0.7 ms 的送出／睡眠誤差（440 → 432＋27 步 ≈ 實測 0.435～0.45 s），取中間 0.35。
# 這是 iPhone 7／8 的值；每台不同時寫在 GAUGE[台]["step_extra_ms"]（XS 2.65）
JB_STEP_MS = 16
JB_STEP_EXTRA_MS = 0.35

# 找不到自己的球時「拉弓不放手、看箭頭」（ms/battle/aim_probe.py，2026-12-22）：手機上要有 ~/bin/aimprobe（msctl/src/aimprobe.c）。
# 「手指移回起點放手＝取消、不發射」2026-12-22 實機驗過：iPhone 8、XS 各 4 次都沒射出去，球心誤差 1～4 u。實機驗過的那一台才能是 True；測試時用環境變數 MS_AIM_PROBE：
# "1"＝找不到球才探測；"verify"＝看得到球時也探測（一次執行最多 aim_probe.VERIFY_MAX 次），拿球號的位置核對、確認球沒射出去。
# iPad、主手機沒有 aimprobe，改用錄影＋一次多點拖曳（IphoneUseDevice.aim_probe、ms/battle/aim_film.py）：
# 2026-12-23 刷羈絆實機驗過（iPad 2 次、主手機 1 次，誤差 1～3 u，都沒射出去）。每次執行仍要先驗過一次（aim_probe_mode）；環境變數要用 MS_AIM_PROBE_DEV 點名才會套到它們。
# MS_AIM_PROBE_DEV="ipad"（逗號分隔）：環境變數只對點名的裝置生效，其他裝置照 AIM_PROBE 的預設。例：MS_AIM_PROBE=verify MS_AIM_PROBE_DEV=ipad
AIM_PROBE = {"iphone8": True, "iphonexs": True, "ipad": True, "main16pm": True}
AIM_PROBE_NAMED = ("ipad", "main16pm")


def _aim_probe_env(name: str) -> str:
    """環境變數有沒有指定這台的模式：""＝沒有、"1"、"verify"。"""
    env = os.environ.get("MS_AIM_PROBE", "")
    devs = [d.strip() for d in os.environ.get("MS_AIM_PROBE_DEV", "").split(",") if d.strip()]
    return env if env in ("1", "verify") and (name in devs if devs else name not in AIM_PROBE_NAMED) else ""


def aim_probe_test(name: str) -> bool:
    """這台正在做實機驗證（環境變數指定 verify）：驗滿 VERIFY_MAX 次、錄影留著查。平常用的時候兩樣都不做。"""
    return _aim_probe_env(name) == "verify"


def aim_probe_mode(name: str) -> str:
    """這台的探測模式：""＝關、"1"＝找不到自己的球才探測、"verify"＝看得到也探測來核對。"""
    if name not in AIM_PROBE:
        return ""
    on = _aim_probe_env(name) or ("1" if AIM_PROBE[name] else "")
    # 錄影分不出「回起點才放手」和「在終點就放手」（箭頭都會消失）：iPad、主手機每次執行都要先在看得到自己球時驗過一次，才准拿箭頭的位置發射
    return "verify" if on and name in AIM_PROBE_NAMED else on


def aim_probe_on(name: str) -> bool:
    return bool(aim_probe_mode(name))


# iphone-use 的探測手勢：在中央按下 → move_ms 拉到底 → 停 hold_ms（箭頭完全伸出，錄影約 28 fps 有 20 張）→ move_ms 回中央 → 停 back_ms → 放手。
# 整段按壓 30＋120＋700＋120＋200＝1.17 秒，一次呼叫送完（拖曳的每段移動時間最少 80 毫秒）；要比 aim_probe 等「沒有回應」多給的時間短。
FILM = {"press_ms": 30, "move_ms": 120, "hold_ms": 700, "back_ms": 200}
FILM_READY_S = 1.5       # 開始錄影後最多等這麼久看到有畫面進來；沒有就不碰螢幕
FILM_LEAD_S = 0.45       # 有畫面之後、按下之前至少再錄這麼久（要有按下前的底圖）
FILM_TAIL_S = 0.25       # 拖曳回來後再錄這麼久才停（串流有延遲，要錄到箭頭消失）
FILM_SEND_S = 5.0        # 從開始準備到送出拖曳最多這麼久，超過就不拉：iphone-use 碰到已釋放的手機會自己重連、最多等 150 秒才回來，那時可能已經換人
FILM_KEEP_N = 30         # 每台最多留幾段 *_probe.mp4（capture_retention 只管圖片）


def film_most(call_s: float) -> float:
    """錄影裡箭頭最多該出現幾秒：整段按壓＋0.1，或這次拖曳呼叫實際花的時間 − 0.2（手機端比排的慢時跟著放寬；按下前至少 0.2 秒的額外時間）。
    照排的是約 0.95 秒。"""
    return max(film_press() + 0.1, call_s - 0.2)


def film_press() -> float:
    """整段按壓幾秒（1.17）。"""
    return (FILM["press_ms"] + 2 * FILM["move_ms"] + FILM["hold_ms"] + FILM["back_ms"]) / 1000


def film_reply(text: str) -> str:
    """拖曳的回應："owned"（別人佔用，沒送出）、"not_sent"、"unknown"（可能碰過螢幕）、"ok"。有任何失敗跡象、又沒說 not_sent 的都當 unknown
    （iphone-use 文件：502／504 outcome_unknown、409 control_scope_changed 都可能已經做了）。"""
    if "phone_owned" in text:
        return "owned"
    t = re.sub(r'"\w+"\s*:\s*null\b', "", text)               # 成功的回應可能帶 "error":null
    if re.search(r'outcome"?\s*[:=]\s*"?unknown|outcome_unknown', t):
        return "unknown"
    if re.search(r'outcome"?\s*[:=]\s*"?not_sent', t):
        return "not_sent"
    return "unknown" if re.search(r'"?ok"?\s*[:=]\s*false|error|fail|timed out|timeout|interrupted|control_scope_changed', t) else "ok"


def film_views(name: str) -> List[Tuple[float, Tuple[float, float, float, float]]]:
    """錄影裡這台的畫面可能長怎樣：[(整個畫面 寬/高, 遊戲直條範圍)]。iPad 橫放、直放兩種（aim_film.open_strip 看圖決定）。"""
    if name == "ipad":
        return [(1200 / 838, PROFILES["ipad"]["rect"]), (838 / 1200, IPAD_PORTRAIT_RECT)]
    return [(PROFILES[name]["aspect"], PROFILES[name]["rect"])]


_ocr_lock = threading.Semaphore(3)
GAME_APP = "怪物彈珠"       # iphone-use 元素清單第 1 行的 App 名稱（主手機、iPad 都是這個）

# 戰鬥畫面底部隊伍列（遊戲座標）：四格頭像的 x 範圍、頭像與名字的 y 範圍
TEAM_SLOTS_X = [(0.02, 0.20), (0.21, 0.39), (0.40, 0.58), (0.59, 0.77)]
TEAM_PORTRAIT_Y = {k: v["portrait_y"] for k, v in PROFILES.items()}
TEAM_NAME_Y = {k: v["name_y"] for k, v in PROFILES.items()}
DECK_STRIP_Y = {k: v["deck_y"] for k, v in PROFILES.items()}
LUCIFER_REF = os.path.join(HERE, "tools", "fixtures", "bond", "lucifer_ref_{}.png")
LUCIFER_MAX_DIFF = 40      # 路西法 0~32、其他角色 50 以上（2026-11-04 三台示範畫面）


def vision_ocr(png: str) -> List[Dict[str, Any]]:
    with _ocr_lock:
        out = subprocess.run([OCR_BIN, png], capture_output=True, text=True, check=True).stdout
    return json.loads(out or "[]")


def decode_grab(raw: bytes) -> Tuple[float, Any]:
    """~/bin/grab 的輸出（格式見 msctl/src/grab.c：「MSG1」、寬、高；每張 double 時間＋寬×高 RGB565）→ (第一張的拍攝時間, RGB 陣列)。"""
    import numpy as np
    if len(raw) < 12 or raw[:4] != b"MSG1":
        raise ValueError("grab 輸出格式不對")
    w, h = (int(v) for v in np.frombuffer(raw[4:12], "<u4"))
    n = 8 + w * h * 2
    if not (0 < w <= 4096 and 0 < h <= 4096) or len(raw) < 12 + n:
        raise ValueError("grab 沒有拍到畫面")
    cap = float(np.frombuffer(raw[12:20], "<f8")[0])
    a = np.frombuffer(raw[20:12 + n], "<u2").reshape(h, w)
    img = np.stack([(a >> 11) << 3, ((a >> 5) & 63) << 2, (a & 31) << 3], -1).astype("u1")
    return cap, img


def zoom_items(png: str, rect: Tuple[float, float, float, float], gy0: float = 0.08, gy1: float = 0.74,
               scale: int = 2) -> List[Dict[str, Any]]:
    """把戰場（遊戲座標 gy0～gy1）裁下來放大 scale 倍再辨識一次，回傳遊戲座標的文字。
    球的序數標籤被技能特效蓋住時，原圖讀不到、放大後讀得到（2026-11-18 iPhone 8 的「2nd」，整回合沒出手）。"""
    from PIL import Image
    x0, y0, x1, y1 = rect
    im = Image.open(png).convert("RGB")
    W, H = im.size
    top, bot = y0 + gy0 * (y1 - y0), y0 + gy1 * (y1 - y0)
    crop = im.crop((int(x0 * W), int(top * H), int(x1 * W), int(bot * H)))
    crop = crop.resize((crop.width * scale, crop.height * scale))
    tmp = png[:-4] + "_zoom.png"
    crop.save(tmp)
    try:
        items = vision_ocr(tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return [dict(i, x=i["x"], y=gy0 + i["y"] * (gy1 - gy0)) for i in items]


class Device:
    name = "?"
    can_switch = False      # 能不能換帳號、存回（只有越獄小帳）
    cheap_look = False      # 截圖便不便宜（走 USB、不發燙）
    guard_app = False       # 前景不是怪物彈珠就不截圖、不點、不拉（主手機、iPad；farm_coop 打開）

    def __init__(self, name: str, log) -> None:
        self.name = name
        self.log = log
        self.profile = PROFILES[name]
        self.rect = self.profile["rect"]
        self.settle = self.profile["settle"]
        self.last_look_s = 0.0
        os.makedirs(os.path.join(SHOT_DIR, name), exist_ok=True)
        self.last_png = ""
        self.orbs = None      # orb_ledger.OrbWatch：目前這個小帳的寶珠紀錄

    # 截圖座標 <-> 遊戲座標
    def to_game(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        x0, y0, x1, y1 = self.rect
        return [dict(i, x=(i["x"] - x0) / (x1 - x0), y=(i["y"] - y0) / (y1 - y0))
                for i in items if x0 <= i["x"] <= x1]

    def to_screen(self, gx: float, gy: float) -> Tuple[float, float]:
        x0, y0, x1, y1 = self.rect
        return x0 + gx * (x1 - x0), y0 + gy * (y1 - y0)

    last_snap_s = last_ocr_s = 0.0     # 最近一次截圖、全文辨識各花幾秒（看畫面計時日誌用）

    def look(self) -> List[Dict[str, Any]]:
        t = time.time()
        png = self.snap()
        items = self._ocr(png)
        self.last_look_s = time.time() - t
        return self._feed(items)

    def snap(self) -> str:
        """只截圖、不做文字辨識（2026-12-13，戰鬥中 hud 省 OCR 用）：和 look() 同一個截圖方法、同一個檔，更新 last_png。
        之後要文字就呼叫 read()（對同一張辨識，不重拍）。"""
        png = os.path.join(SHOT_DIR, self.name, "now.png")
        t = time.time()
        self._shot(png)
        self.last_png = png
        self.last_snap_s = time.time() - t
        return png

    def read(self) -> List[Dict[str, Any]]:
        """對 snap() 剛拍的那一張（last_png）做文字辨識：和 look() 的後半段一樣（寶珠、隊伍小圖照舊）。"""
        return self._feed(self._ocr(self.last_png))

    def _ocr(self, png: str) -> List[Dict[str, Any]]:
        t = time.time()
        items = self.to_game(vision_ocr(png))
        self.last_ocr_s = time.time() - t
        return items

    def _feed(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        w = getattr(self, "orbs", None)   # 小帳換進來後：順便讀畫面上方的寶珠數（orb_ledger.py）
        if w:
            w.feed(items)
            w.team(self, items)           # 經過「選擇隊伍」畫面就存隊伍小圖（team_snap.py）
        return items

    def keep(self, tag: str) -> str:
        """把目前截圖另存（認不出的畫面、停止時）。"""
        dst = os.path.join(SHOT_DIR, self.name, f"{time.strftime('%m%d-%H%M%S')}_{tag}.png")
        if self.last_png and os.path.exists(self.last_png):
            subprocess.run(["cp", self.last_png, dst])
        try:        # 舊圖轉 JPG／超過上限刪最舊：節流 10 分鐘、背景執行緒、錯誤不外拋（capture_retention.py）
            from ms.core import capture_retention
            capture_retention.kick(SHOT_DIR)
        except Exception:  # noqa: BLE001
            pass
        return dst

    def tap(self, gx: float, gy: float, why: str) -> None:
        sx, sy = self.to_screen(gx, gy)
        self.log(f"[{self.name}] -> tap ({gx:.3f}, {gy:.3f}) {why}")
        self._tap(sx, sy)

    def drag(self, g1: Tuple[float, float], g2: Tuple[float, float], ms: int, why: str, gauge: bool = False) -> bool:
        """回傳 False＝確定沒送出（主手機／iPad 前景不是遊戲、iphone-use 回 not_sent 或呼叫失敗）；其他都當作送出了。
        gauge＝這一發是聚能拉弓：只有越獄機（JailbreakDevice.drag）會用到；這裡（主手機、iPad）照舊。"""
        s1, s2 = self.to_screen(*g1), self.to_screen(*g2)
        self.log(f"[{self.name}] -> drag ({g1[0]:.3f},{g1[1]:.3f})->({g2[0]:.3f},{g2[1]:.3f}) {ms}ms {why}")
        return self._drag(s1, s2, ms) is not False

    def gauge_pull(self, target_ms: int) -> Tuple[int, int]:
        """聚能總按壓 target_ms → (要傳給 drag 的 ms, 估計的實際總按壓 ms)。預設：drag 的 ms 就是總按壓。"""
        return int(target_ms), int(target_ms)

    def gauge_snap(self, png: str) -> Dict[str, Any]:
        """放手後的那一張驗證圖（只拍一張、不重試、不動 last_png）：{"png", "t0" 開始, "t1" 回來, "cap" 手機上的拍攝時間或 None}。
        失敗就丟例外（呼叫端記「看不到」）。"""
        raise NotImplementedError(f"{self.name} 不支援聚能驗證截圖")

    def ss(self) -> Optional[Dict[str, Any]]:
        """這台量過的 SS 位置（PROFILES["ss"]）；沒量過回 None。"""
        return PROFILES[self.name].get("ss")

    def pixel(self, gx: float, gy: float) -> Optional[Tuple[int, int, int]]:
        """最後一張截圖在遊戲座標 (gx, gy) 那一個像素的顏色（細邊框用；mean_rgb 會把細線平均掉）。"""
        from PIL import Image
        if not self.last_png:
            return None
        im = Image.open(self.last_png).convert("RGB")
        W, H = im.size
        x0, y0, x1, y1 = self.rect
        x, y = int((x0 + gx * (x1 - x0)) * W), int((y0 + gy * (y1 - y0)) * H)
        return im.getpixel((x, y)) if 0 <= x < W and 0 <= y < H else None

    def mean_rgb(self, gx: float, gy: float, rx: float = 0.02, ry: float = 0.012) -> Optional[Tuple[float, float, float]]:
        """最後一張截圖在遊戲座標 (gx, gy) 附近的平均顏色。"""
        from PIL import Image
        if not self.last_png:
            return None
        im = Image.open(self.last_png).convert("RGB")
        W, H = im.size
        x0, y0, x1, y1 = self.rect
        px = lambda g: x0 + g * (x1 - x0)
        py = lambda g: y0 + g * (y1 - y0)
        box = (int(px(gx - rx) * W), int(py(gy - ry) * H), int(px(gx + rx) * W), int(py(gy + ry) * H))
        return im.crop(box).resize((1, 1)).getpixel((0, 0))

    def lucifer_slots(self) -> List[int]:
        """比對底部隊伍列的頭像，回傳是路西法的槽位（1~4）。用裝置自己的參考頭像。"""
        import numpy as np
        from PIL import Image
        if not self.last_png:
            return []
        im = Image.open(self.last_png).convert("RGB")
        W, H = im.size
        x0, y0, x1, y1 = self.rect
        ya, yb = TEAM_PORTRAIT_Y[self.name]
        try:
            ref = np.asarray(Image.open(LUCIFER_REF.format(self.name)).convert("RGB"), dtype=float)
        except OSError:                  # 這台沒有參考頭像（iPhone XS）：當作沒看到，靠其他裝置合併的；沒有路西法照樣打
            if not self.__dict__.get("_no_luc_ref"):
                self._no_luc_ref = True
                self.log(f"[{self.name}] 沒有路西法的參考頭像，這台不認路西法（用其他裝置看到的）")
            return []
        out = []
        for k, (a, b) in enumerate(TEAM_SLOTS_X, 1):
            box = (int((x0 + a * (x1 - x0)) * W), int((y0 + ya * (y1 - y0)) * H),
                   int((x0 + b * (x1 - x0)) * W), int((y0 + yb * (y1 - y0)) * H))
            c = np.asarray(im.crop(box).resize((24, 16)), dtype=float)
            if float(np.abs(c - ref).mean()) <= LUCIFER_MAX_DIFF:
                out.append(k)
        return out

    def aspect(self) -> float:
        """遊戲畫面 寬/高（像素比），用來讓拖曳方向在畫面上是真的角度。"""
        return self.profile["aspect"]

    def in_game(self) -> bool:
        """怪物彈珠是不是在前景。只有開了 guard_app 的裝置才真的查。"""
        return True

    # 只有部分裝置做得到的事：做不到就明講，不要讓腳本自己去摸 dev.m
    def launch_game(self) -> None:
        raise NotImplementedError(f"{self.name} 不能由腳本開遊戲")

    def kill_game(self) -> None:
        raise NotImplementedError(f"{self.name} 不能由腳本關遊戲")

    def hold(self, gx: float, gy: float, ms: int, why: str) -> None:
        raise NotImplementedError(f"{self.name} 不支援長按")

    def close(self) -> None:
        pass

    # 子類別實作
    def _shot(self, png: str) -> None: ...
    def _tap(self, sx: float, sy: float) -> None: ...
    def _drag(self, s1, s2, ms: int) -> None: ...


class JailbreakDevice(Device):
    """越獄小帳手機（iPhone 8／iPhone 7／iPhone XS）：SSH 控制，另外負責切換帳號、存回。每台一個 msctl.Phone。"""
    cheap_look = True   # 截圖走 idevicescreenshot，不經 iphone-use，可以看得比較密
    can_switch = True

    def __init__(self, name: str, log) -> None:
        super().__init__(name, log)
        if MSCTL_DIR not in sys.path:
            sys.path.insert(0, MSCTL_DIR)
        import msctl  # noqa
        self.m = msctl.Phone(name)

    def _shot(self, png: str) -> None:
        self.m.shot(png)

    def glance(self, timeout: float = 4.0) -> str:
        """只截圖、不做文字辨識（球在飛的時候找球號用）。存成另一張，不動 last_png。
        超過 timeout 秒就把截圖程序收掉、丟例外（平常 0.6～2.6 秒）；look() 的行為不變。"""
        png = os.path.join(SHOT_DIR, self.name, "fast.png")
        if getattr(self.m, "grab_shot", False):     # 測試的假手機沒有這個屬性：照 iPhone 7／8
            # XS 沒有 DDI，不能用 idevicescreenshot：改走手機上的 ~/bin/grab 拍一張全解析度（MS_GRAB_DIV=1，和 look() 的
            # msctl Phone.shot 同一個解析度），照樣受 timeout 限制（Phone.shot 固定 30 秒，這裡不能用）
            from PIL import Image
            raw = subprocess.run(["ssh", "-o", "BatchMode=yes", self.name, "MS_GRAB_DIV=1 ~/bin/grab 0.01 60 -"],
                                 capture_output=True, check=True, timeout=timeout).stdout
            Image.fromarray(decode_grab(raw)[1]).save(png)
            return png
        subprocess.run(["idevicescreenshot", "-u", self.m.udid, png], capture_output=True, check=True, timeout=timeout)
        return png

    def film(self, dst: str, secs: float, fps: int) -> None:
        """背景錄畫面（手機上的 ~/bin/grab，只讀畫面）。直接經 SSH 傳回 Mac，不寫在手機上；馬上返回。
        用自己的 SSH 連線，不和觸控共用（大量資料會卡住拉弓）；上一段還沒錄完就不錄。"""
        p = self.__dict__.get("_film")
        if p and p.poll() is None:
            raise RuntimeError("上一段錄影還沒結束")
        with open(dst, "wb") as f, open(dst[:-4] + ".log", "wb") as e:
            self._film = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "ControlMaster=no", "-o", "ControlPath=none", "-o", "ConnectTimeout=3",
                              "-o", "ServerAliveInterval=3", "-o", "ServerAliveCountMax=2", self.name, f"~/bin/grab {secs:.1f} {fps} -"],
                             stdin=subprocess.DEVNULL, stdout=f, stderr=e)

    def _pt(self, sx: float, sy: float) -> str:
        """截圖正規化座標 → ~/bin/touch 的點座標字串（單位是這台的點：msctl Phone.points，iPhone 7／8 是 375x667、XS 375x812）。"""
        pw, ph = getattr(self.m, "points", (375, 667))     # 測試的假手機沒有這個屬性：照 iPhone 7／8
        return f"{sx * pw:.1f} {sy * ph:.1f}"

    def _tap(self, sx: float, sy: float) -> None:
        self.m.sh(f"~/bin/touch tap {self._pt(sx, sy)}")

    def _drag(self, s1, s2, ms: int) -> None:
        self.m.sh(f"~/bin/touch swipe {self._pt(*s1)} {self._pt(*s2)} {ms}")

    last_gshot: Optional[Dict[str, Any]] = None   # 最近一發聚能閉環的結果（gshot 的 JSON＋via）；給之後寫紀錄用

    def drag(self, g1: Tuple[float, float], g2: Tuple[float, float], ms: int, why: str, gauge: bool = False) -> bool:
        """gauge＝聚能那一發，而且 GAUGE[這台]["closed_loop"] 開著：改用 ~/bin/gshot（看聚能條、滿格就放）。
        其他拖曳完全照舊（touch swipe）。日誌照樣先寫一行 -> drag，拉完再寫一行聚能閉環的結果。"""
        if not (gauge and GAUGE.get(self.name, {}).get("closed_loop")):
            return super().drag(g1, g2, ms, why)
        s1, s2 = self.to_screen(*g1), self.to_screen(*g2)
        self.log(f"[{self.name}] -> drag ({g1[0]:.3f},{g1[1]:.3f})->({g2[0]:.3f},{g2[1]:.3f}) {ms}ms {why}")
        return self._gshot(s1, s2, ms)

    def _gauge_target(self) -> int:
        """沒有聚能條時放手的總按壓：和開環一樣的目標（gauge.target_ms：GAUGE 的 ms，auto 開著用校正值）。"""
        try:
            from ms.battle import gauge as GA
            return int(GA.target_ms(self))
        except Exception:
            return int(GAUGE.get(self.name, {}).get("ms") or GAUGE_MS)

    GSHOT_PRE_DOWN = {"missing": "手機上沒有 ~/bin/gshot", "nodown": "gshot 還沒按下就失敗", "badargs": "gshot 參數不對、沒有按下"}
    GSHOT_MODES = {"full": "看到滿格就放", "near": "錯過一輪滿格，下一輪快滿就放", "predict": "錯過一輪滿格，照週期（歸零＋450ms）放",
                   "nobar": "沒有聚能條，照時間放", "timeout": "一直沒看到滿格也沒看到歸零，到上限才放",
                   "fallback": "擷取失敗，照時間放", "watchdog": "看門強制放手", "signal": "收到訊號，放手後結束"}

    def _gshot(self, s1, s2, ms: int) -> bool:
        """手機上跑 gshot shot（同一條 SSH）。只有「確定還沒按下」（沒有 gshot、nodown、badargs）才改用 touch swipe 拉一次；
        指令有跑到（遠端 shell 印了 __gshot_rc）但 JSON 讀不懂 → 當作已經拉了，絕不重拉。
        SSH 本身失敗（ssh 結束碼 255，例如連不上）：遠端指令最後一定是 echo（結束碼 0），所以 check=True 只會在 SSH 失敗時丟
        RuntimeError → 和舊的 touch swipe 一樣往外丟（這裡不重拉）。結果存在 self.last_gshot。"""
        g = GAUGE.get(self.name, {})
        mx = int(g.get("max_ms") or GSHOT_MAX_MS)
        mv = int(g.get("move_ms") or GSHOT_MOVE_MS)
        fb = min(self._gauge_target(), mx)
        args = f"{self._pt(*s1)} {self._pt(*s2)} {mv} {mx} {fb}"
        self.last_gshot = None
        out = self.m.sh(f"if [ -x ~/bin/gshot ]; then ~/bin/gshot shot {args}; echo \"__gshot_rc=$?\"; "
                        f"else echo '{{\"mode\":\"missing\"}}'; fi") or ""
        rc = re.search(r"__gshot_rc=(-?\d+)", out)
        rc = int(rc.group(1)) if rc else None
        r = None
        for line in reversed(out.strip().splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    r = json.loads(line)
                except ValueError:
                    r = None
                break
        if not isinstance(r, dict) or "mode" not in r:
            self.last_gshot = {"mode": "unknown", "via": "gshot", "rc": rc, "raw": out[-200:]}
            self.log(f"[{self.name}] 聚能閉環：gshot 有跑（結束碼 {rc}）但回傳讀不懂，當作已經拉了（不重拉）：{out.strip()[-120:]!r}")
            return True
        mode = r.get("mode")
        if mode in self.GSHOT_PRE_DOWN:
            self.last_gshot = dict(r, via="touch_swipe")
            why = self.GSHOT_PRE_DOWN[mode] + (f"（{r['err']}）" if r.get("err") else "")
            self.log(f"[{self.name}] 聚能閉環沒用上：{why}；還沒按下，改用舊的 touch swipe {ms}ms 拉這一次")
            self._drag(s1, s2, ms)
            return True
        self.last_gshot = dict(r, via="gshot")
        num = lambda k, f="{:.0f}": f.format(r[k]) if isinstance(r.get(k), (int, float)) else "—"
        text = self.GSHOT_MODES.get(mode, f"結果 {mode}")
        self.log(f"[{self.name}] 聚能閉環：{text}（{mode}），按壓 {num('press_ms')}ms，看到滿格 {num('detect_ms')}ms，"
                 f"聚能條 {num('bar_ms')}ms 出現，{r.get('frames', 0)} 張（每張 {num('frame_ms', '{:.1f}')}ms）"
                 + (f"，錯誤：{r['err']}" if r.get("err") else ""))
        return True

    def gauge_pull(self, target_ms: int) -> Tuple[int, int]:
        """touch swipe 只能做到 16 ms 一格（見 JB_STEP_MS）：選最接近目標的步數，傳 16×步數。每步另外多的 ms 每台不同
        （GAUGE[台]["step_extra_ms"]，沒寫就是 JB_STEP_EXTRA_MS）：iPhone 7／8 485 → 30 步、傳 480、實際約 490；
        XS 485 → 26 步、傳 416、實際約 485。"""
        e = GAUGE.get(self.name, {}).get("step_extra_ms", JB_STEP_EXTRA_MS)
        k = max(1, round(target_ms / (JB_STEP_MS + e)))
        return JB_STEP_MS * k, round(k * (JB_STEP_MS + e))

    def gauge_snap(self, png: str) -> Dict[str, Any]:
        """手機上的 ~/bin/grab 只拍一張（0.01 秒、每秒 60 張＝剛好 1 張；只讀畫面），帶手機上的拍攝時間。
        走同一條 SSH（拉弓已經結束，不會互卡）；3 秒拿不到就放棄。半解析度 375×667，OCR 讀得到 FANTASTIC（tools/test_gauge.py）。
        XS 的 grab 預設也是每點一像素（375×812），同樣是半解析度；用的地方（gauge.bar_state 經 view.load）都先縮放成寬 750，
        所以不另外指定 MS_GRAB_DIV（全解析度 1125×2436 要傳 5 MB，會拖慢這張驗證圖）。"""
        from PIL import Image
        t0 = time.time()
        raw = subprocess.run(["ssh", "-o", "BatchMode=yes", self.name, "~/bin/grab 0.01 60 -"],
                             capture_output=True, check=True, timeout=3).stdout
        t1 = time.time()
        cap, img = decode_grab(raw)
        Image.fromarray(img).save(png)
        return {"png": png, "t0": t0, "t1": t1, "cap": cap}

    def aim_probe(self, g1: Tuple[float, float], g2: Tuple[float, float], why: str) -> Tuple[List[Any], Dict[str, Any]]:
        """按住 g1 拉到 g2、拍箭頭、移回 g1 才放手（手機上的 ~/bin/aimprobe；中途斷線、逾時也由手機自己回起點放手）。
        回（[按下前, 按住, 按住, 回起點後] 的 RGB 陣列, 結果）。結果的 mode：ok；capture／signal／watchdog／unknown＝可能碰過螢幕、沒有圖；
        missing／nodown／badargs＝確定沒碰螢幕。不丟例外。"""
        import numpy as np
        pw, ph = getattr(self.m, "points", (375, 667))
        self.log(f"[{self.name}] -> aimprobe ({g1[0]:.3f},{g1[1]:.3f})->({g2[0]:.3f},{g2[1]:.3f}) {why}")
        cmd = (f"if [ -x ~/bin/aimprobe ]; then MS_SCREEN={pw}x{ph}@{3 if ph == 812 else 2} ~/bin/aimprobe "
               f"{self._pt(*self.to_screen(*g1))} {self._pt(*self.to_screen(*g2))}; else echo '{{\"mode\":\"missing\"}}' >&2; fi")
        try:
            r = subprocess.run(["ssh", "-o", "BatchMode=yes", self.name, cmd], capture_output=True, timeout=6)
        except (OSError, subprocess.TimeoutExpired) as e:
            return [], {"mode": "unknown", "err": type(e).__name__}
        info: Dict[str, Any] = {"mode": "unknown", "err": r.stderr.decode("utf-8", "replace").strip()[-120:]}
        for line in reversed(r.stderr.decode("utf-8", "replace").splitlines()):
            if line.startswith("{"):
                try:
                    info = json.loads(line)
                except ValueError:
                    pass
                break
        if info.get("mode") != "ok":
            return [], info
        raw = r.stdout
        try:
            w, h = (int(v) for v in np.frombuffer(raw[4:12], "<u4"))
            n = 8 + w * h * 2
            if raw[:4] != b"MSG1" or (w, h) != (pw, ph) or len(raw) != 12 + 4 * n:
                raise ValueError(f"{raw[:4]!r} {w}x{h} {len(raw)}")
            return [decode_grab(raw[:12] + raw[12 + i * n:12 + (i + 1) * n])[1] for i in range(4)], info
        except ValueError as e:
            return [], {"mode": "unknown", "err": f"圖讀不懂：{e}"}

    def launch_game(self) -> None:
        self.m.launch_game()

    def kill_game(self) -> None:
        self.m.kill_game()

    def hold(self, gx: float, gy: float, ms: int, why: str) -> None:
        sx, sy = self.to_screen(gx, gy)
        self.log(f"[{self.name}] -> hold ({gx:.3f}, {gy:.3f}) {ms}ms {why}")
        self.m.sh(f"~/bin/touch hold {self._pt(sx, sy)} {ms}")

    def open_url(self, url: str, why: str) -> None:
        """在手機上開網址（uiopen；遊戲的好友連結會直接交給遊戲處理）。"""
        if "'" in url or not url.startswith("https://"):
            raise ValueError(f"網址格式不對：{url}")
        self.log(f"[{self.name}] -> open_url {url} {why}")
        self.m.sh(f"uiopen '{url}'")


def wait_drivable(c: Any, tries: int) -> Dict[str, Any]:
    """連線並等到可以操作（每 3 秒看一次），回最後的狀態。
    上一支腳本剛釋放時狀態還是「釋放中」（releasing），ensure_drivable 不會重連；等它變成「已釋放」後要補一次重連，
    不然只會一直等到逾時（2026-11-30 08:46 iPad：釋放後馬上啟動，等了 2 分鐘連不上）。最多補一次，不連續重連。"""
    st = c.ensure_drivable()
    again = False
    for _ in range(tries):
        if st.get("drivable"):
            break
        time.sleep(3)
        st = c.status()
        if hasattr(c, "check_link"):
            c.check_link(st)               # 等的時候使用者按了斷開：不等了、不再重連
        if (st.get("released") and not again and not st.get("drivable")
                and not any(st.get(k) for k in ("releasing", "reconnecting", "warming"))):
            again = True
            st = c.ensure_drivable()
    return st


class MainNotReady(RuntimeError):
    """主手機這次用不了（沒接上、要解鎖、連不回來、被別的工作階段佔用）：刷羈絆照樣跑，只是沒有主帳。"""


MAIN_WAIT_S = 60.0       # 主手機最多等這麼久；看到它有動靜（鎖著、暖機、重連中）就從那一刻再給 MAIN_ALIVE_S
MAIN_ALIVE_S = 45.0
MAIN_CAP_S = 150.0       # 不管怎樣的總上限
MAIN_GONE_S = 20.0       # 重連之後（或剛有動靜之後）這麼久內讀到離線不算數：重連途中會短暫寫離線／沒接上
MAIN_AWAY_CONFIRM_S = 5.0  # phone_link.present 說不在要撐這麼久才算（它有 4 秒快取，重連途中可能閃一下）
MAIN_GONE_BUSY_S = 30.0  # 一邊寫「沒接上」一邊寫「重連中」最多等這麼久：人在外面時它會一直這樣寫（2026-12-22 12:47、12:49 兩次都等滿 60 秒）


def wait_main(c: Any, log: Any, say: Any = None) -> None:
    """主手機可有可無（2026-12-22 使用者）：可以操作才返回，不然丟 MainNotReady。
    沒接上（離線）就馬上放棄、一次重連都不送；已釋放（正常狀態）只送一次 phone_reconnect。
    使用者沒有要連（指揮艙沒按連接，見 iPhoneClient.wanted）而且現在不能操作：馬上放棄，什麼都不送。
    有要連時，手機在不在看 phone_link.present()：iphone-use 暫停後 setup_blocked_on 會停在舊的 not_connected，插著線也一樣。
    鎖著＝手機在旁邊、等人輸入密碼：同時寫「沒接上」也不放棄。say：等待期間每次看狀態都叫一次（寫進狀態檔給指揮艙看）；丟例外就不等了。"""
    t0 = time.time()
    end, sent, alive, said, away = t0 + MAIN_WAIT_S, None, None, False, None
    link = c.link() if hasattr(c, "link") else None
    while True:
        st = c.status()
        now = time.time()
        hint = str(st.get("hint") or "")
        gone = st.get("setup_blocked_on") == "not_connected" or st.get("device_state") == "offline"
        busy = bool(st.get("reconnecting") or st.get("warming") or st.get("releasing"))
        lock = bool(st.get("locked") or st.get("setup_phase") == "lock-wait")
        owner, left = st.get("owner"), st.get("owner_lease_remaining_secs")
        held = (isinstance(owner, str) and owner and iphone_use_owner("main16pm") not in owner
                and isinstance(left, (int, float)) and left > 0)           # 點擊會被擋（phone_owned）
        if st.get("drivable") and not held:
            return
        here = None
        if link is not None and not held:
            if not c.wanted():
                raise MainNotReady(LINK_OFF)
            try:
                here = link.present("main16pm")
            except Exception as e:
                log(f"[main16pm] 查不到有沒有接上：{e}")
            if getattr(link, "connecting", lambda n: False)("main16pm"):
                busy = True                # 指揮艙正在連接：等它，不再多送一次重連
            released = bool(st.get("released") or st.get("device_state") == "released")
            stale = gone and here is True and not busy and not lock       # 接著線，狀態卻停在「沒接上」：和已釋放一樣要重連
            if here is not None or released and not st.get("reconnecting"):
                gone = False
            away = (away or now) if here is False else None
            if away and now - away >= MAIN_AWAY_CONFIRM_S:
                raise MainNotReady("主手機沒有接上")
        else:
            stale = False
        if lock or busy and not gone:       # 沒接上時的「重連中」不算手機有動靜
            alive, end = now, max(end, now + MAIN_ALIVE_S)
        end = min(end, t0 + MAIN_CAP_S)
        raw = "、".join(f"{k}={str(st.get(k))[:3] + '…' if k == 'owner' else st.get(k)}" for k in ("device_state", "setup_phase", "setup_blocked_on", "owner", "owner_lease_remaining_secs")
                        if st.get(k) not in (None, ""))          # 擁有者名稱只寫開頭（完整的不進日誌）
        since = max((t for t in (sent, alive) if t is not None), default=t0 if busy else None)
        if gone and not lock and (since is None or now - since >= (MAIN_GONE_BUSY_S if busy else MAIN_GONE_S)):
            raise MainNotReady(f"主手機沒有接上（離線；{raw}）")
        if sent is None and not (held or busy or gone or lock or here is False) and (
                stale or st.get("released") or st.get("device_state") == "released" or ("released" in hint and "reconnect" in hint)):
            log("[main16pm] 主手機沒在連線，重連一次" if stale else "[main16pm] 主手機已釋放，重連一次")
            c.call_tool("phone_reconnect")
            sent = time.time()
            continue
        if now >= end:
            why = "主手機被別的工作階段佔用" if held else "主手機要解鎖" if lock else f"主手機 {now - t0:.0f} 秒內連不上"
            raise MainNotReady(f"{why}（{raw}）")
        if lock and not said:
            said = True
            log(f"[main16pm] 等主手機解鎖／輸入密碼（最多等到開始後 {MAIN_CAP_S:.0f} 秒，過了這輪就不帶主帳）")
        if say:
            say("等主手機解鎖／輸入密碼" if lock else "等主手機連線")
        time.sleep(3)


def keep_ipad(name: str) -> bool:
    """這台是不是「不准釋放、也不准自動重連」的 iPad：MS_KEEP_IPAD=1（值正好 "1"）。主手機一律不是。"""
    return name == "ipad" and os.environ.get("MS_KEEP_IPAD") == "1"


KEEP_WAIT = 10          # 不准重連時：暖機、暫時連不到，最多再看幾次狀態（每 3 秒一次，只讀狀態）


def kept_state(st: Dict[str, Any]) -> str:
    """MS_KEEP_IPAD=1 時怎麼看 phone_status："ok" 可以操作、"wait" 再等等看（暖機、重連中、離線）、"stop" 馬上停（釋放中、已釋放、要密碼）。
    已釋放優先於 drivable（這時叫任何工具都可能把它叫回來）；但標著暖機／重連中的，released 只是還沒清掉。"""
    busy = bool(st.get("reconnecting") or st.get("warming"))
    if st.get("releasing") or ((st.get("released") or st.get("device_state") == "released") and not busy):
        return "stop"
    if st.get("drivable"):
        return "ok"
    return "stop" if st.get("locked") or st.get("setup_phase") == "lock-wait" else "wait"


def iphone_use_owner(name: str) -> str:
    """iphone-use 擁有者。只有 iPad 且 MS_KEEP_IPAD=1（值正好 "1"）且外部有設 IPHONE_USE_OWNER（非空）時沿用外部的，
    讓腳本共用主對話已握住的 iPad（2026-12-09 使用者不在家，iPad 不准釋放）；其他情況一律 ms-bond。"""
    ext = os.environ.get("IPHONE_USE_OWNER", "")
    if keep_ipad(name) and ext:
        return ext
    return "ms-bond"


class IphoneUseDevice(Device):
    """iphone-use 控制（主手機 default、iPad ipad）。"""
    # iPad 方向（最近一張截圖，含 gauge_snap）：None＝還沒截過，照橫放。遊戲座標和方向無關，只有換成螢幕座標時要看它。
    # 最後一張截圖之後才轉的方向偵測不到（iphone-use 的狀態、元素清單都沒有方向欄位，不為此多截圖）
    _portrait: Optional[bool] = None
    _turned = False      # 最近一張和前一張方向不同：畫面可能還在轉，下一張方向一樣之前不送點擊、拉弓
    _need_shot = False   # 重連過、還沒有新的截圖：手上的畫面和座標是重連前的（重連可能卡一分鐘），不送
    _conv = False        # 最近一次 to_screen 用的是不是直放（送出前和 _portrait 對不上＝座標是照舊方向算的）
    drag_hold_ms = 120   # 拖曳前按住多久。刷羈絆、訓練冒險用 120；統一引擎的關卡要聚能，farm_event 改成 30（和舊腳本 gauge_hold_ms 一樣）

    def __init__(self, name: str, instance: str, log, optional: bool = False, say: Any = None) -> None:
        """optional：這台可有可無（刷羈絆的主手機）——很快就決定能不能用，不能用丟 MainNotReady（wait_main，say 也見那裡）。"""
        super().__init__(name, log)
        sys.path.insert(0, HERE)
        from ms_pilot.core.client import iPhoneClient, resolve_mcp_binary
        owner = iphone_use_owner(name)
        self.log(f"[{name}] iphone-use 擁有者：{owner}")
        old = os.environ.copy()
        os.environ["IPHONE_USE_INSTANCE"] = instance
        os.environ["IPHONE_USE_OWNER"] = owner
        path = resolve_mcp_binary() if instance == "default" else os.path.expanduser(
            f"~/.iphone-use/instances/{instance}/runtime/iPhoneUse.app/Contents/MacOS/iphone-use-mcp")
        try:
            self.c = iPhoneClient(mcp_path=path)
        finally:
            os.environ.clear()
            os.environ.update(old)
        if keep_ipad(name):
            try:
                self._require_kept()
            except Exception:
                self.c.close(release=False)      # 收掉子行程，不送釋放
                raise
            st = {"drivable": True}
        elif optional:
            try:
                wait_main(self.c, log, say)
            except Exception as e:
                self._drop(e)                    # 可能剛重連過：照紅線 4 釋放、收掉子行程，不留下背景重試
                raise
            st = {"drivable": True}
        elif name == "main16pm":
            try:
                st = wait_drivable(self.c, 40)
                if not st.get("drivable"):
                    raise RuntimeError(f"{name} 無法控制：{st.get('hint')}")
            except Exception as e:
                self._drop(e)
                raise
        else:
            st = wait_drivable(self.c, 40)
        if not st.get("drivable"):
            raise RuntimeError(f"{name} 無法控制：{st.get('hint')}")
        self.lock = threading.Lock()

    def _drop(self, e: Exception) -> None:
        """主手機開不起來：釋放、收掉子行程。沒按連接的什麼都沒送過，不用再暫停；其他一定 give_up（client.settle）。
        指揮艙正在連接／續簽的不能動：釋放、give_up 會把使用者按的那次連接關掉，只收子行程。"""
        if hasattr(self.c, "console_busy") and self.c.console_busy():
            self.log(f"[{self.name}] 指揮艙正在連接主手機，不釋放、不關閉那次連接")
            self.c.close(release=False)
            return
        self.c.quit_why = "" if LINK_OFF in str(e) else str(e)
        if self.c.quit_why or not hasattr(self.c, "link") or self.c.link() is None:
            self.c.close()
        else:
            self.c.close(release=False)

    keep_link = False    # 主手機能操作、只是沒開遊戲就不帶主帳：close 時還能操作就把連接留著（見 _keep_linked）
    quit_why = ""        # 不是正常收工（刷羈絆主帳退出）：close 時主手機一定 give_up

    def _awake(self) -> None:
        """MS_KEEP_IPAD=1 的 iPad：呼叫工具前先看狀態，不能操作就停。iphone-use 的截圖、元素、點擊碰到已釋放的手機會自己把它叫回來
        （等於重連）。其他情況什麼都不做。"""
        if keep_ipad(self.name):
            self._require_kept()

    _status_ms: Optional[List[float]] = None     # 保留模式每次讀 phone_status 花幾毫秒（收尾寫一行）

    def _require_kept(self) -> None:
        """MS_KEEP_IPAD=1：只讀 phone_status，可以操作才返回，不然丟例外（怎麼看狀態見 kept_state）；暖機、離線最多等 KEEP_WAIT 次。
        絕不送 phone_reconnect：重連可能跳出密碼，使用者不在家（2026-12-22 使用者要求）。
        等過的話手上的畫面和座標是等待前的：設 _need_shot，看過新的截圖之前不送點擊、拉弓。"""
        if self._status_ms is None:
            self._status_ms = []
        st: Dict[str, Any] = {}
        for n in range(KEEP_WAIT + 1):
            if n:
                time.sleep(3)
            t = time.time()
            st = self.c.status()
            self._status_ms.append((time.time() - t) * 1000)
            state = kept_state(st)
            if state == "ok":
                return
            self._need_shot = True
            if state == "stop":
                break
        raise RuntimeError("iPad 現在不能操作（已釋放、離線或要密碼），MS_KEEP_IPAD=1 不自動重連，停止；請在 iPad 旁邊重新連線後再開始"
                           f"（device_state={st.get('device_state')}、setup_phase={st.get('setup_phase')}：{str(st.get('hint') or '')[:160]}）")

    def _shot(self, png: str) -> None:
        with self.lock:
            self._awake()
            img = self._retry(self.c.get_screenshot_image)
            if img is None:
                raise RuntimeError(f"{self.name} 截圖失敗")
            self._note_shot(img)
        self._upright(img).save(png)

    def _upright(self, img: Any) -> Any:
        """每一張截圖存檔前都要經過這裡：iPad 直放的換成橫放規格。其他裝置（主手機本來就是直的）原圖回傳。"""
        return ipad_landscape(img) if self.name == "ipad" else img

    def _note_shot(self, img: Any) -> None:
        """拿到新截圖：記下 iPad 的方向。要在 self.lock 裡叫（送出前的最後檢查也在 lock 裡，兩邊才不會交錯）；這裡不拿 lock。"""
        if self.name != "ipad":
            self._need_shot = False
            if hasattr(self, "c"):
                self.c.stale = False
            return
        p = ipad_portrait(img)             # 比例不對會丟例外：方向不更新、照樣算沒有新截圖
        self._need_shot = False
        self._turned = self._portrait is not None and p != self._portrait
        if self._turned or (p and self._portrait is None):
            self.log(f"[{self.name}] 螢幕{'轉成' if self._turned else '是'}{'直放' if p else '橫放'}，座標跟著換")
        self._portrait = p

    def to_screen(self, gx: float, gy: float) -> Tuple[float, float]:
        self._conv = bool(self._portrait)
        if not self._conv:
            return super().to_screen(gx, gy)
        x0, y0, x1, y1 = IPAD_PORTRAIT_RECT
        return x0 + gx * (x1 - x0), y0 + gy * (y1 - y0)

    def _reconnect(self, why: str) -> None:
        """閒置釋放或連線斷掉：重連並等到可以操作（2026-11-05 iPad 等房間時被釋放）。"""
        self._need_shot = True             # 重連期間畫面、方向都可能變了：看過新的截圖之前不送點擊、拉弓
        if keep_ipad(self.name):
            self.log(f"[{self.name}] iphone-use 呼叫失敗（{why}），看狀態（MS_KEEP_IPAD=1，不重連）")
            self._require_kept()           # 還能操作＝只是單次失敗，照舊往下；不能操作就丟例外
            return
        self.log(f"[{self.name}] iphone-use 呼叫失敗（{why}），重連")
        st = wait_drivable(self.c, 20)
        if st.get("drivable"):
            return
        raise RuntimeError(f"{self.name} 重連後仍無法控制：{st.get('hint')}")

    def _retry(self, fn):
        """只給截圖用（唯讀，可以重做）：失敗就重連再試一次。"""
        try:
            r = fn()
            if r is not None:
                return r
            why = "截圖是空的"
        except Exception as e:
            why = str(e)
        self._reconnect(why)
        return fn()

    def _input(self, fn) -> bool:
        """點擊／拖曳不重送：送出後才失敗的話，手機可能已經收到了（重送會連點出擊、體力罐）。
        只重連，交給下一次看畫面再決定要不要點。回傳 False＝不確定有送出（呼叫失敗、回 not_sent）。"""
        try:
            r = fn()
        except Exception as e:
            self._reconnect(str(e))
            return False
        text = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) if isinstance(r, dict) else ""
        if "phone_owned" in text:
            # 別的工作階段（例如 Claude 自己用工具點過）佔著這台：點擊根本沒送出，不能當作點了（2026-11-06 iPad 連點出擊沒反應）
            raise RuntimeError(f"{self.name} 被別的工作階段佔用，點擊沒送出；等對方釋放後再開始")
        if "outcome=not_sent" in text or (isinstance(r, dict) and r.get("outcome") == "not_sent"):
            self.log(f"[{self.name}] 點擊沒送出：{text[:160]}")
            return False
        return True

    def front_app(self, reconnect: bool = True) -> str:
        """前景 App 的名稱（iphone-use 元素清單第 1 行，不截圖；2026-11-30 主手機、iPad 各量 5 次都是 0.1～0.2 秒）。
        讀不到就回空字串。只讀名稱：iPad 橫放時元素座標是轉過的，不能拿來點。
        讀不到又不能操作（被釋放、斷線）：和截圖一樣重連再讀一次，重連不了就丟例外；reconnect=False 就回空字串、不重連。"""
        def read() -> str:
            try:
                r = self.c.call_tool("phone_elements", {"limit": 1})
            except Exception:
                return ""
            m = re.search(r'^#0 \[Application\] "([^"\n]*)"', r, re.M) if isinstance(r, str) else None
            return m.group(1) if m else ""
        with self.lock:
            self._awake()
            app = read()
            if not app and reconnect and not self.c.status().get("drivable"):
                self._reconnect("讀不到前景 App")
                app = read()
            return app

    def in_game(self) -> bool:
        return not self.guard_app or self.front_app() == GAME_APP       # 讀不到也當成不在遊戲裡

    def _can_send(self) -> bool:
        """點擊、拉弓送出前查前景（可能要 0.2 秒，讀不到時會重連）。不在遊戲裡就不送（和「點擊沒送出」一樣，看下一張畫面再決定）。
        查完再看手上的座標還能不能用（_fresh）；真正送出時在 lock 裡還會再看一次。"""
        if not self.guard_app:
            self._awake()                  # 有開前景檢查時 front_app 會看
        ok = self.in_game()
        if not ok:
            self.log(f"[{self.name}] 前景不是{GAME_APP}（或讀不到），這一下沒有送出")
        return ok and self._fresh()

    def _fresh(self) -> bool:
        """這一下的座標是不是照最近的畫面算的：重連後還沒截圖、螢幕剛轉方向、換算座標之後方向變了 → 不送，等下一張截圖重算。"""
        why = ("iphone-use 剛重連、還沒重新截圖" if self._need_shot else
               "主手機剛恢復、還沒重新截圖" if getattr(getattr(self, "c", None), "stale", False) else
               "螢幕剛轉方向" if self._turned or self._conv != bool(self._portrait) else "")
        if why:
            self.log(f"[{self.name}] {why}，這一下沒有送出")
        return not why

    def _tap(self, sx: float, sy: float) -> None:
        if not self._can_send():
            return
        with self.lock:
            if self._fresh():
                self._input(lambda: self.c.tap(sx, sy))

    def _drag(self, s1, s2, ms: int) -> bool:
        if not self._can_send():
            return False
        with self.lock:
            return self._fresh() and self._input(lambda: self.c.drag(s1[0], s1[1], s2[0], s2[1], hold_ms=self.drag_hold_ms, duration_ms=ms))

    def gauge_pull(self, target_ms: int) -> Tuple[int, int]:
        """iphone-use 的拖曳：先按住 drag_hold_ms 再拉 duration_ms，總按壓＝兩個相加（30＋455＝485）。"""
        return max(1, int(target_ms) - int(self.drag_hold_ms)), int(target_ms)

    def gauge_snap(self, png: str) -> Dict[str, Any]:
        """只呼叫一次 phone_screenshot（不走 _shot 的重連重試：重連可能卡 60 秒；也不蓋掉 now.png）。
        guard_app 開著（日常用機）：前景不是怪物彈珠就不截（和 look 一樣；查前景約 0.1～0.2 秒，會讓這張晚一點）。"""
        if self.guard_app and not self.in_game():
            raise RuntimeError("前景不是怪物彈珠，不截圖")
        t0 = time.time()                   # 不先看狀態（_awake）：拉弓送出前剛看過，多問一次會讓這張晚拍
        with self.lock:
            img = self.c.get_screenshot_image()
            t1 = time.time()
            if img is None:
                raise RuntimeError(f"{self.name} 截圖是空的")
            self._note_shot(img)
        self._upright(img).save(png)
        return {"png": png, "t0": t0, "t1": t1, "cap": None}

    # ---- 拉弓看箭頭（ms/battle/aim_probe.py；開關見 aim_probe_mode）----
    aim_probe_late_s = 14.0      # 這一回合開始超過這麼久就不探測：探測約 5 秒＋確認約 3 秒＋選路線、發射約 2 秒，30 秒內要做完（越獄機 18 秒）

    def _record(self, action: str) -> str:
        """phone_record，回文字。MCP 失敗時不丟例外、只回一段文字，所以呼叫端要自己看內容。"""
        with self.lock:
            r = self.c.call_tool("phone_record", {"action": action})
        return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)

    def _record_on(self, since: float) -> str:
        """開始錄影，等到有畫面進來。回空字串＝在錄；其他＝原因（沒有在錄，或已經停掉）。「已經有人在錄」、被別人佔用：不去動它。"""
        from ms.core import film_guard as FG
        try:
            text = self._record("start")
        except Exception as e:
            if not re.search(r"already|phone_owned", str(e)):
                raise                                   # 不知道有沒有開始：由 aim_probe 停
            text = str(e)
        if re.search(r"already", text):
            return "already：已經有別的錄影在跑，不動它"
        if "phone_owned" in text:
            return "被別的工作階段佔用"
        t0 = time.time()
        while re.search(r"record", text) and not re.search(r"fail|error|unavailable|not recording|nothing was", text):
            text = self._record("status")
            n = re.search(r'"?frames"?\s*[:=]\s*(\d+)|(\d+) frames\b', text)      # 實際回的是「recording …mp4 · 0.0 s · 0 frames · 0 bytes」（2026-12-23 iPad）
            if re.search(r"fail|error|not recording", text) or not re.search(r"record|frames", text):
                break
            if n is None or int(n[1] or n[2]) >= 2:     # 狀態裡沒有張數：只能靠 FILM_LEAD_S，按下前沒錄到的話挑圖時不用
                return ""
            if time.time() - t0 > FILM_READY_S:
                text = f"{FILM_READY_S} 秒內沒有畫面進來"
                break
            time.sleep(0.1)
        self._drop_film(FG.film_path(self._record("stop"), since), keep=False)      # 沒在錄也只是回 nothing was recording
        return f"錄影沒有開始：{text[:160]}"

    def _film_guard(self, since: float) -> Any:
        """保險（ms/core/film_guard.py）：這支腳本死掉或卡住，由它停錄影。"""
        env = dict(os.environ, IPHONE_USE_MCP_PATH=self.c.mcp_path, IPHONE_USE_OWNER=self.c.owner,
                   IPHONE_USE_INSTANCE="default" if self.name == "main16pm" else self.name)
        return subprocess.Popen([sys.executable, "-m", "ms.core.film_guard", "12", repr(since)], cwd=HERE, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    def _probe_ready(self) -> bool:
        """錄影前、拉之前各看一次：前景要是怪物彈珠（主手機平常沒開 guard_app，這裡一定查；不為此重連），座標還是新的。"""
        if self.guard_app:
            return self._can_send()
        if self.front_app(reconnect=False) != GAME_APP:
            self.log(f"[{self.name}] 前景不是{GAME_APP}（或讀不到），不錄影、不拉")
            return False
        return self._fresh()

    def _strip(self, png: str) -> Any:
        """截圖裡的遊戲畫面，縮成寬 375 的 RGB 陣列。"""
        import numpy as np
        from PIL import Image
        from ms.battle import aim_film as AF
        im = Image.open(png).convert("RGB")
        x0, y0, x1, y1 = self.rect
        return np.asarray(im.resize((AF.W, round(AF.W / self.aspect())), Image.BOX, box=(x0 * im.width, y0 * im.height, x1 * im.width, y1 * im.height)))

    def aim_probe(self, g1: Tuple[float, float], g2: Tuple[float, float], why: str) -> Tuple[List[Any], Dict[str, Any]]:
        """越獄機 aim_probe 的 iphone-use 版：開始錄影 → 一次多點拖曳（g1 → g2 停住 → g1 停住 → 放手）→ 停錄影 → 挑四張。回傳格式一樣；不丟例外。
        mode：ok；capture＝碰過螢幕、圖不能用；unknown＝拖曳沒有回應；skip＝這次確定沒碰螢幕（前景不是遊戲、剛轉方向…），下次可以再試；
        missing／nodown＝沒碰螢幕，而且再試也一樣（沒有 ffmpeg、不能錄影、被別人佔用）。up_t＝拖曳回來（已放手）的時間。
        整個手勢是**一個**請求：送出之後 Mac 這邊斷線，手機應該還是會做完、在 g1 放手（從「一次拖曳＝一個請求」推的，沒驗過）；
        手機端的 runner 在按住途中死掉就不知道會在哪裡放手——最壞是在 g2 放手＝往左或右射出去一發，由 aim_probe.Prober 事後看出來。"""
        from ms.battle import aim_film as AF
        from ms.core import film_guard as FG
        self.log(f"[{self.name}] -> 錄影探測 ({g1[0]:.3f},{g1[1]:.3f})->({g2[0]:.3f},{g2[1]:.3f}) 停 {FILM['hold_ms']}ms 再回起點 {why}")
        no = lambda mode, err: ([], {"mode": mode, "err": str(err)[-200:]})
        guard, rec, sent, text, stopped, judge = None, False, "", "", "", False      # judge：拖曳送出過，錄影要拿來看
        up = t0 = 0.0
        begin, since = time.time(), FG.now()
        try:
            if not AF.tool("ffmpeg"):
                return no("missing", "找不到 ffmpeg")
            ref = self._strip(self.last_png)
            s1, s2 = self.to_screen(*g1), self.to_screen(*g2)       # 要在 _probe_ready 之前：它會核對座標是照最近的方向算的
            if not self._probe_ready():                 # 前景不是遊戲就不錄（日常用機）
                return no("skip", "這時不能送")
            now_rec = self._record("status")
            if "record" in now_rec and not re.search(r'not recording|nothing was|"recording"\s*:\s*(null|false)', now_rec):
                return no("nodown", "already：已經有別的錄影在跑，不動它")      # 先看再開：保險程式才不會停到別人的
            guard = self._film_guard(since)
            rec = True                                  # 從這裡起不管怎麼離開都要停
            err = self._record_on(since)
            if err:
                rec = False
                return no("nodown", err)
            time.sleep(FILM_LEAD_S)
            ok = self._probe_ready()                    # 會拿 self.lock，要在外面叫
            with self.lock:
                if not (ok and self._fresh()):
                    return no("skip", "這時不能送")
                if time.time() - begin > FILM_SEND_S:
                    return no("skip", f"準備花了 {time.time() - begin:.1f} 秒，太久，不拉")
                sent, t0 = "unknown", time.time()
                pt = lambda s, ms: dict({"x": round(s[0], 4), "y": round(s[1], 4)}, **({"dwell_ms": ms} if ms else {}))
                r = self.c.run_steps([{"kind": "drag", "points": [pt(s1, 0), pt(s2, FILM["hold_ms"]), pt(s1, FILM["back_ms"])],
                                       "hold_ms": FILM["press_ms"], "duration_ms": FILM["move_ms"]}], observe=False)
            up = time.time()
            text = r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
            self.log(f"[{self.name}] 拖曳回應（{up - t0:.2f} 秒）：{text[:160]}")
            say = film_reply(text)
            if say in ("owned", "not_sent"):
                sent = ""
                return no("nodown", "被別的工作階段佔用") if say == "owned" else no("skip", text[:160])
            if say == "ok" and up - t0 < film_press() - 0.05:       # 比按壓還快就回來：不是做完才回，不知道什麼時候放手
                text = f"拖曳 {up - t0:.2f} 秒就回來，比按壓 {film_press():.2f} 秒短：{text}"
            elif say == "ok":
                sent = "ok"
            time.sleep(FILM_TAIL_S)
            judge = True
        except Exception as e:
            if not sent:
                return no("skip", f"{type(e).__name__}: {e}")
            text, judge = f"{type(e).__name__}: {e}", True
        finally:
            if rec:
                try:
                    stopped = self._record("stop")
                    if re.search(r"fail|error", stopped) and ".mp4" not in stopped:
                        raise RuntimeError(stopped[:160])
                    rec = False
                except Exception as e:
                    self.log(f"[{self.name}] 錄影停止失敗（{type(e).__name__}: {e}），交給保險程式再停一次")
            if guard:
                self._end_guard(guard, done=not rec)
            path = FG.film_path(stopped, since)
            if not judge:                               # 沒拉（可能就是切到別的 App 了）、或腳本要結束：這段一定刪
                self._drop_film(path, keep=False)
        if sent != "ok":
            self._drop_film(path, keep=aim_probe_test(self.name))
            return no("unknown", text)
        try:
            if not path:
                raise ValueError(f"沒有拿到錄影檔：{stopped[:120]}")
            f, t, how = AF.open_strip(path, ref, film_views(self.name))
            four, say = AF.pick(f, t, g1, g2, self.profile["field"], FILM["hold_ms"] / 1000, film_most(up - t0))
        except Exception as e:
            four, how, say = None, f"{type(e).__name__}", str(e)
        self.log(f"[{self.name}] 錄影 {how}；{say}")
        self._drop_film(path, keep=aim_probe_test(self.name))      # 平常一律刪：拉弓途中可能切到別的 App（日常用機）
        return (four, {"mode": "ok", "up_t": up, "film": f"{how}；{say}"}) if four else ([], {"mode": "capture", "err": say[-200:], "up_t": up})

    @staticmethod
    def _end_guard(guard: Any, done: bool) -> None:
        """done＝錄影停好了。不是的話直接關掉管線，保險程式馬上去停。"""
        try:
            if done:
                guard.stdin.write(b"done\n")
            guard.stdin.close()
            guard.wait(timeout=2)
        except Exception:
            pass

    def _drop_film(self, path: str, keep: bool) -> None:
        """自己這次錄的檔：實機驗證（aim_probe_test）時留到 .debug_captures/bond/<裝置>/*_probe.mp4，其他刪掉（iPad、主手機是日常用機，不留錄影）。"""
        if not path:
            return
        try:
            if keep:
                import shutil
                d = os.path.join(SHOT_DIR, self.name)
                os.makedirs(d, exist_ok=True)
                shutil.move(path, os.path.join(d, f"{time.strftime('%m%d-%H%M%S')}_probe.mp4"))
                old = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith("_probe.mp4")), key=os.path.getmtime)
                for f in old[:-FILM_KEEP_N]:
                    os.remove(f)
            else:
                os.remove(path)
        except OSError as e:
            self.log(f"[{self.name}] 錄影檔沒收好（{e}）：{path}")

    def _keep_linked(self) -> bool:
        """主手機沒開怪物彈珠而退出（keep_link）、使用者按過「連接」、現在還能操作：不釋放，不然下次又要輸密碼（2026-12-22 使用者抱怨一直要密碼）。
        這是紅線 4（結束必釋放）的例外，要 bond_config.json 的 keep_main_link 打開才會用到（farm_bond，預設關）；指揮艙按「關閉」或閒置久了照樣會放開。其他情況（沒按連接、鎖著、斷線、查不到）都照舊釋放。"""
        try:
            return bool(self.name == "main16pm" and self.keep_link and self.c.link() is not None and self.c.wanted()
                        and self.c.status().get("drivable"))
        except Exception:
            return False

    def close(self) -> None:
        if self._keep_linked():
            self.log(f"[{self.name}] 主手機還能操作，連接留著、不釋放（打開{GAME_APP}再按開始就能用，不用重輸密碼）")
            self.c.close(release=False)
            return
        if keep_ipad(self.name):
            # 使用者不在家時 iPad 釋放後重連可能要人輸密碼（2026-12-09 使用者要求）：只結束子行程，不送釋放
            if self._status_ms:
                ms = sorted(self._status_ms)
                self.log(f"[{self.name}] 狀態查詢 {len(ms)} 次，中位 {ms[len(ms) // 2]:.0f} 毫秒、最久 {ms[-1]:.0f} 毫秒")
            self.log(f"[{self.name}] iPad 依使用者要求不釋放（MS_KEEP_IPAD=1）")
            self.c.close(release=False)
            return
        if self.name == "main16pm":
            self.c.quit_why = self.quit_why
            if hasattr(self.c, "console_busy") and self.c.console_busy():
                self.log(f"[{self.name}] 指揮艙正在連接主手機，不釋放、不關閉那次連接")
                self.c.close(release=False)
                return
        try:
            self.c.release_owner()
        finally:
            self.c.close()


GUARD_DEVICES = ("ipad",)       # 點擊、拉弓前先查前景 App 是不是怪物彈珠（iPad 是日常用機；和 farm_event.GUARD_DEVICES 一樣）


def guard_device(dev: Any) -> None:
    """iPad 打開前景 App 檢查（_can_send：前景不是怪物彈珠就不送點擊）；其他裝置不動。訓練冒險、刷羈絆用。"""
    if dev.name in GUARD_DEVICES:
        dev.guard_app = True


def devlock():
    """msctl/devlock.py：裝置鎖、帳號鎖（不同腳本可以同時跑在不同裝置上）。"""
    if MSCTL_DIR not in sys.path:
        sys.path.insert(0, MSCTL_DIR)
    import devlock as d
    return d


def open_device(name: str, log, task: str = "", optional: bool = False, say: Any = None) -> Device:
    """打開一台裝置，並拿這台的裝置鎖。別的腳本在用就丟 devlock.Busy（訊息寫是誰在用）。
    optional：可有可無的主手機，見 IphoneUseDevice（越獄機沒有差別）。"""
    if name not in ("iphone8", "iphone7", "iphonexs", "main16pm", "ipad"):
        raise ValueError(name)
    if not task:
        from ms.core import orbs as orb_ledger
        task = orb_ledger.script_name()
    dl = devlock()
    dl.hold_device(name, task)
    try:
        if name in ("iphone8", "iphone7", "iphonexs"):
            return JailbreakDevice(name, log)
        return IphoneUseDevice(name, "default" if name == "main16pm" else "ipad", log, **({"optional": True, "say": say} if optional else {}))
    except Exception:
        dl.release_device(name)
        raise


# iPhone 8 和 iPhone 7 一樣是 750×1334：書庫位置先沿用 iPhone 7 量的（2026-12-02）。篩選面板「無陷阱」的字對不上 NO_TRAP_TOL 就停，不會亂點。
PROFILES["iphone8"]["library"] = dict(PROFILES["iphone7"]["library"])
