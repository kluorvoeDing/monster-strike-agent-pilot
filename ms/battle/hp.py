"""
我方 HP 條（戰鬥畫面下方面板「HP ▭▭▭ 目前/上限」）讀填色比例（2026-12-08）。只讀圖，不碰手機。

輸入：view.load 的陣列（寬 750 的遊戲畫面）。位置都是 iPhone 7／8（750x1334）的 u，別台用 view.y_shift 上下平移
（主手機、iPad 縮成寬 750 後大小一樣，只是平移；同 view「別台的 y」）。

量測依據（只讀硬碟上的真實截圖，2026-12-08）：
- 列：iPhone 8 tools/fixtures/bond/20261104-224806/iphone8/151.png 逐列看，HP 條的填色在 y 1003～1016；同一秒 iPad 130、
  16PM 157 平移後填色列是 1001～1014、1002～1016（差 1～2 u）。三台都是滿的只取中間 ROWS＝1005～1012。
- 欄：ml_work/dataset_v2 裡 6 張 HP 數字看得清楚的殘血截圖（iPhone 7 4 張、16PM 2 張；1993/70261、10944/80404、21194/70258、
  33283/102885、27221/70261、43094/102885），填色右緣對 HP 比例線性擬合：左端 XL＝104、右端 XR＝569（殘差 −6～+2 u，
  −6 那張剛扣血、條還在動）。
- 顏色：填色是亮黃綠（G>190、R>60、G−B>100；左黃 R 約 250、右綠 R 約 100～150 的漸層）；扣掉的是黑（約 0,0,0）或剛扣的暗紅（約 58,6,3／98,16,9）。
  面板變暗（暫停、對話框、別人回合時整條灰綠或灰紫，例：90801/93801 整條 134,135,83）、技能特效（整條黃白閃光）時填色不是亮黃綠，
  讀成「未知」，不能讀成殘血（2026-12-08 dataset_v2 729 張裡 11 張整條灰暗，滿血的也有）。
- HP 數字（白字＋青字）蓋在條的右邊（5 位數約 x 365、6 位數約 x 352 以後），所以只在 XT＝345 以左找填色右緣；
  填到 XT 以後只知道「至少 52%」（12/8 出手前截圖 590 張：XT 原本 360 時有 136 張填色停在數字邊 353～359、被讀成未知）。

回傳 read(a)：{ratio, low, device, why}
- ratio：0～1，看不清楚是 None；填色超過 XT 時是下限（at_least=True）。
- low：ratio < LOW（0.35）；看不清楚或這台沒驗證過是 None（不觸發）。
"""
from typing import Any, Dict, Optional

REF_ROWS = (1005, 1012)       # iPhone 8 的 u（含），三台都是填色的列
XL, XR = 104.0, 569.0         # 條內左右端（u）
XT = 345                      # 右邊有 HP 數字蓋住（6 位數的數字從 x 約 352 開始），填色右緣只在這以左找
LOW = 0.35                    # 低於這個比例算殘血
LEAD = 3                      # 條的最左邊 LEAD 欄內要有填色（不然是整條變暗／特效／不是戰鬥畫面）
GAP = 2                       # 填色裡容許的小缺口（欄）
AFTER = 24                    # 填色右緣之後要看這麼多欄
AFTER_EMPTY = 0.8             # 右緣之後這麼多比例的欄要是「扣掉的血」（黑或暗紅），不然是特效擋住，讀成未知
# 驗證過的裝置（不在這裡的回 low=None，不觸發）。2026-12-08 把硬碟上所有截圖（.debug_captures、tools/fixtures；去重後
# iPhone 7／8 3911 張、16PM 815 張、iPad 620 張）都讀一遍，讀得出比例（不是未知、不是「至少」；當時 XT＝360）的逐張對照畫面上的 HP 數字：
# - iPhone 7／8：12 張（3%～54%，含殘血 2 張），讀值比數字多 0.003～0.006（XL 略偏）；
# - 16PM：7 張（33%～51%，含殘血 2 張），同樣多 0.003～0.004；
# - iPad：0 張（硬碟上沒有 iPad 半血以下的戰鬥截圖；滿血的 123 張都讀成「至少」、列對得上），**沒驗證，不判斷殘血**。
# 各台讀成殘血的只有上面那 4 張真殘血，沒有誤判。（tools/test_board_v2.py）
# 實際出手前截圖（.debug_captures/shots/iphone7、iphone8 的 *_before.jpg 590 張，XT＝345）：「至少 52%」565 張、讀出比例 4 張、
# 未知 21 張（整條變暗 15 張、特效蓋住 6 張，逐張看過都對）；真殘血 3 張只讀出 1 張（另 2 張被特效／剛扣血的紫色段擋住 → 未知、不觸發）。
VERIFIED = ("iphone8", "main16pm")


def _fill(c: Any) -> Any:
    return (c[..., 1] > 190) & (c[..., 0] > 60) & (c[..., 1] - c[..., 2] > 100)


def _empty(c: Any) -> Any:
    """扣掉的血：黑（最亮的通道 < 60）或暗紅（R 主導、G、B 都很低）。"""
    mx = c.max(-1)
    return (mx < 60) | ((c[..., 0] > 40) & (c[..., 0] < 160) & (c[..., 1] < 40) & (c[..., 2] < 40))


def read(a: Any, device: Optional[str] = None) -> Dict[str, Any]:
    """a：view.load 的陣列（寬 750）。device：哪一台（None＝從圖高認，detector.device_of）。"""
    import numpy as np
    from ms.battle import detector as DT
    from ms.battle import view as V
    out: Dict[str, Any] = {"ratio": None, "low": None, "at_least": False, "device": "", "why": ""}
    try:
        h, w = int(a.shape[0]), int(a.shape[1])
        dev = device if device is not None else DT.device_of(h)
        out["device"] = dev
        sh = V.y_shift(h)
        if w != 750 or sh is None or not dev:
            out["why"] = f"認不得這張圖的裝置（{w}x{h}）"
            return out
        y0, y1 = int(round(REF_ROWS[0] + sh)), int(round(REF_ROWS[1] + sh))
        if y0 < 0 or y1 >= h:
            out["why"] = "HP 條超出畫面"
            return out
        m = np.median(np.asarray(a[y0:y1 + 1], dtype=np.int32), axis=0)       # 每一欄取中位數（壓掉細字）
        x0, x1 = int(round(XL)) + 2, int(round(XR))
        fc = _fill(m)
        if not fc[x0:x0 + LEAD].any():
            out["why"] = "HP 條最左邊不是亮黃綠（畫面變暗、特效蓋住或不是戰鬥畫面）"
            return out
        x, miss = x0, 0
        while x < x1 and miss <= GAP:
            miss = 0 if fc[x] else miss + 1
            x += 1
        edge = x - miss                  # 最後一個填色欄的下一欄
        if edge >= XT:
            r = (XT - XL) / (XR - XL)
            out.update(ratio=round(r, 3), at_least=True, why=f"HP 至少 {r:.0%}（填色超過數字開始的地方）")
        else:
            seg = m[edge + 1:min(edge + 1 + AFTER, XT)]
            frac = float(_empty(seg).mean()) if len(seg) else 0.0
            if frac < AFTER_EMPTY:
                out["why"] = f"填色右緣（x {edge}）後面不是扣掉的血（黑／暗紅只佔 {frac:.0%}），可能是特效擋住"
                return out
            r = max(0.0, min(1.0, (edge - XL) / (XR - XL)))
            out.update(ratio=round(r, 3), why=f"HP 約 {r:.0%}")
        if dev not in VERIFIED:
            out["why"] += f"；{dev} 沒驗證過，不判斷殘血"
            return out
        out["low"] = bool(out["ratio"] < LOW and not out["at_least"])
        return out
    except Exception as e:             # 讀不到就是未知，不能擋出手
        out["why"] = f"讀 HP 失敗（{type(e).__name__}: {e}）"
        return out
