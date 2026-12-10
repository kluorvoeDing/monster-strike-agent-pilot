"""2026-12-07 首次 aim="smart" 實機 2 場（iPhone 8、A28 全反射隊、lib_notrap）複盤的回歸測試。不碰手機、不啟動伺服器。

圖：tools/fixtures/smart_1207/<場次 HHMMSS>_<第幾發>_before.jpg（19 張，真實出手前截圖原檔，
.debug_captures/shots/iphone8/20261207-195621_*（第 1 場 8 發）、20261207-200037_*（第 2 場 11 發）複製過來）；
shots.json 是同一批 shots.jsonl 的精簡欄位（me、balls、aspect、kind、實機 mode／deg）。

三個痛點（每項都是先寫這裡的測試、看它在舊程式失敗，再改程式）：
1. ONNX BOSS 框半徑不確定度（planner.NOISE["r_onnx"]）：錄影上 BOSS 實際半寬比 ONNX_BOSS_K 估的大 20～35u
   （第 1 場第 7 發估 75u、實際約 105u；第 2 場第 6 發估 78u、實際約 94～110u）。沒有錄影校準 hit 的 ONNX BOSS 在穩健性擾動
   裡給較大的半徑雜訊，「只在框大小剛好時才成立」的卡點會被 p25_boss 門檻擋掉。實機：第 2 場第 2 發卡點沒成立（白花一回合）、
   第 1 場第 7 發也是對框大小敏感的卡點 → 這兩發要被否決或改選。有 hit 的 BOSS、小怪的雜訊不變（同一組亂數，結果逐位元相同）。
2. 弱點門檻 0.45→0.30（terrain.ONNX_WEAKPOINT_MIN）＋幾何驗證（弱點中心要落在某個 ONNX boss／enemy 框外擴 20u 內）。
   實機 10 張 BOSS／中頭目畫面的真弱點位置是人工看圖確認的（下面 WP_TRUTH）；2-9 的標記被傷害數字遮住、1-7 信心只有 0.16，漏掉可接受。
3. 我方球身上的紫色狀態特效被認成傳送洞（第 2 場第 10 發第 4 顆，warp 信心 0.579）：find_universal(balls=...) 擋掉
   「離我方球心 < 45u 且信心 < 0.72」的 ONNX warp；不傳 balls 時行為不變；羅亞等真傳送洞（信心都 ≥0.81、離球 ≥108u）不受影響。
4. 順便修的 detector 補邊殘留（量 val 時發現）：換長寬比後上一張的像素留在 letterbox 補邊，同一張圖的信心會變。
"""
import json
import math
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools")]
os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))       # 不寫進真正的 shots.jsonl／runs.jsonl
os.environ["MS_USE_ONNX"] = "1"
from ms.battle import detector as DT  # noqa: E402
from ms.battle import planner as RP  # noqa: E402
from ms.battle import smart as SM  # noqa: E402
from ms.battle import terrain as TR  # noqa: E402
from ms.battle import view as V  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
DIR = os.path.join(FX, "smart_1207")
FULL = (0.0, 0.0, 1.0, 1.0)
FIELD = PROFILES["iphone8"]["field"]
STAGE = "lib_notrap"
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


ROWS = {r["key"]: r for r in json.load(open(os.path.join(DIR, "shots.json"), encoding="utf-8"))}
_img: dict = {}


def img(key):
    if key not in _img:
        _img[key] = V.load(os.path.join(DIR, key + "_before.jpg"), FULL)
    return _img[key]


def balls_of(key):
    """實機紀錄的球位（遊戲座標 0～1，shots.jsonl 的 balls）。"""
    return {int(n): (float(v[0]), float(v[1])) for n, v in ROWS[key]["balls"].items()}


def replay(key):
    """照實機那一發重播 smart.decide（球型：A28 全反射；第 2 場第 4 發紀錄沒寫，照隊伍當反射）。"""
    r = ROWS[key]
    a = img(key)
    balls = balls_of(key)
    targets, land = SM.scene(a, STAGE, balls=balls)
    return SM.decide(targets, land, r["kind"] if r["kind"] in ("pierce", "bounce") else "bounce", (), r["me"], balls, FIELD,
                     r["aspect"])


def same_pin(best, deg):
    """還是實機那條卡點（bounce_pin、方向差 < 12 度＝planner 的「同一個方向」）。"""
    return bool(best) and best["mode"] == "bounce_pin" and abs((best["deg"] - deg + 180) % 360 - 180) < 12


# ================================================================ 1. ONNX BOSS 框半徑雜訊
check("planner.NOISE 有 r_onnx，而且比一般 r 大（ONNX BOSS 框沒有錄影校準）", RP.NOISE.get("r_onnx", 0) > RP.NOISE["r"], RP.NOISE)

# 實機 KPI：第 2 場第 2 發（卡點沒成立）、第 1 場第 7 發（對框大小敏感）的 bounce_pin 要被否決或改選
for key in ("200037_002", "195621_007"):
    best, why = replay(key)
    live = ROWS[key]["deg"]
    check(f"{key}（實機 bounce_pin {live:.0f}°）：不再是同一條卡點（否決或改選）", not same_pin(best, live),
          best and (best["mode"], best["deg"], best.get("boss"), best.get("p25_boss")))

# 只有「沒有 hit 的 ONNX BOSS」用 r_onnx；其他敵人用同一組亂數，結果逐位元相同
a7 = img("195621_007")
b7 = balls_of("195621_007")
t7, land7 = SM.scene(a7, STAGE, balls=b7)
me7 = ROWS["195621_007"]["me"]
al7 = [v for n, v in b7.items() if n != me7]
asp7 = ROWS["195621_007"]["aspect"]
plan_ = lambda ts, nz: RP.plan(b7[me7], al7, ts, "bounce", asp7, "pin", field=FIELD, land=land7, robust=True, top=6, noise=nz)
onnx_ = [t for t in t7 if t.get("src") == "onnx"]
check("195621_007：盤面上有 ONNX BOSS（沒有 hit）", len(onnx_) == 1 and not onnx_[0].get("hit"), onnx_)
plain = [dict(t, src="") if t.get("src") == "onnx" else t for t in t7]     # 同一個框、不當成 ONNX → 用一般 r
check("ONNX BOSS 的 r_onnx 調成和 r 一樣時，結果和『不是 ONNX 的同一個框』逐位元相同（亂數抽法沒變）",
      json.dumps(plan_(t7, {"r_onnx": RP.NOISE["r"]})) == json.dumps(plan_(plain, None)))
check("ONNX BOSS 用 r_onnx 時結果確實不同（雜訊有作用到）", json.dumps(plan_(t7, None)) != json.dumps(plan_(plain, None)))
small = [t for t in t7 if not t.get("boss")]
check("沒有 ONNX BOSS 的盤面：r_onnx 怎麼改都逐位元相同", json.dumps(plan_(small, {"r_onnx": 99.0})) == json.dumps(plan_(small, None)))
hit_boss = dict(onnx_[0], hit=[0.0, 0.0, 80.0, 80.0], base=[onnx_[0]["x"], onnx_[0]["y"]])      # 合成：有錄影校準 hit 的同一隻
with_hit = [hit_boss if t is onnx_[0] else t for t in t7]
check("有錄影校準 hit 的 BOSS（即使 src=onnx）：r_onnx 怎麼改都逐位元相同（維持原雜訊）",
      json.dumps(plan_(with_hit, {"r_onnx": 99.0})) == json.dumps(plan_(with_hit, None)))
# smart.nominal 是零誤差重跑：r_onnx 不得混進去（同一個框當不當成 ONNX BOSS，標稱線結果都一樣）
path7 = SM._plan_path(b7[me7], 213.0, t7, "bounce", asp7, FIELD, land7, ())
nom = SM.nominal(b7[me7], 213.0, t7, "bounce", asp7, FIELD, land7, (), path7)
nom_plain = SM.nominal(b7[me7], 213.0, plain, "bounce", asp7, FIELD, land7, (), path7)
check("smart.nominal（零誤差）不受 r_onnx 影響：ONNX BOSS 和『不是 ONNX 的同一個框』結果相同", nom == nom_plain, (nom, nom_plain))

# 實機卡點成立、而且離門檻很遠的那一發要保留（第 2 場第 6 發 0°，p25_boss 6）。第 5 發 p25_boss 剛好 2、要靠新認到的弱點才保住，不在這裡守。
best6, why6 = replay("200037_006")
check("200037_006（實機 bounce_pin 0°、卡點成立）：仍是同一條卡點", same_pin(best6, ROWS["200037_006"]["deg"]),
      best6 and (best6["mode"], best6["deg"], best6.get("p25_boss")) or why6[:200])

# ================================================================ 2. 弱點門檻＋幾何驗證
check("terrain.ONNX_WEAKPOINT_MIN＝0.30（val P≥0.95 下的門檻；見 BATTLE_SPEC §6）", abs(TR.ONNX_WEAKPOINT_MIN - 0.30) < 1e-9, TR.ONNX_WEAKPOINT_MIN)
check("ONNX_CONF 帶 boss／enemy 宿主門檻（單獨呼叫 find_universal 和 smart.scene 看到同一批宿主框）",
      TR.ONNX_CONF.get("boss") == TR.WP_HOST_MIN and TR.ONNX_CONF.get("enemy") == TR.WP_HOST_MIN, TR.ONNX_CONF)
# 人工看圖確認的真弱點（像素，寬 750）。2-9 被傷害數字遮住、1-7 信心 0.16：漏掉可接受，不列入必中。
WP_TRUTH = {"195621_004": (347, 612), "195621_007": (360, 402), "195621_008": (358, 350), "200037_002": (154, 695),
            "200037_003": (153, 702), "200037_005": (279, 755), "200037_006": (141, 692), "200037_009": (406, 812),
            "200037_010": (611, 494), "200037_011": (197, 447)}
MUST = {"195621_004", "195621_008", "200037_002", "200037_003", "200037_005", "200037_006", "200037_010", "200037_011"}
found, fp = set(), []
for key in sorted(ROWS):
    wps = SM.scene(img(key), STAGE, balls=balls_of(key))[1]["weakpoints"]
    for w in wps:
        t = WP_TRUTH.get(key)
        if t and math.dist((w["x"], w["y"]), t) <= 25:
            found.add(key)
        else:
            fp.append((key, w))
check(f"弱點召回：實機 10 張 BOSS／中頭目畫面認到 {len(found)} 張（必中 {len(MUST)} 張：舊門檻只有 5 張）", MUST <= found, sorted(MUST - found))
check("弱點誤報 0（19 張實機畫面）", not fp, fp)

# detector 的 letterbox 補邊：前一張是不同長寬比的圖（例如 iPad 1282 高、主手機 1630 高）時，上一張的像素不能殘留在這一張的補邊裡
# （2026-12-07 量 val PR 時發現：同一張圖在 iPad 圖之後再推論，弱點信心 0.401→0.397，之後一直錯下去）。
_ipad = V.load(os.path.join(FX, "terrain", "roa_left.jpg"), FULL)[:1282]            # 真實圖裁成 iPad 的 750×1282（只為了換長寬比）
_fresh = DT.BoardDetector().detect(img("195621_008"), dict(TR.ONNX_CONF)).to_dict()
_det = DT.BoardDetector()
_det.detect(_ipad, dict(TR.ONNX_CONF))
check("detector：先推論別的長寬比的圖，再推論同一張，結果和全新偵測器一模一樣（補邊沒有殘留）",
      _det.detect(img("195621_008"), dict(TR.ONNX_CONF)).to_dict() == _fresh)

# 幾何驗證（合成 det：真實 fixture 沒有「弱點落在怪物框外」的例子）
a10 = img("200037_010")
H, W_ = float(a10.shape[0]), float(a10.shape[1])


def box(cx, cy, hw, hh, conf):
    """像素中心、半寬半高 → detector 格式（遊戲座標 0～1）。"""
    x0, x1, y0, y1 = (cx - hw) / W_, (cx + hw) / W_, (cy - hh) / H, (cy + hh) / H
    return {"x": cx / W_, "y": cy / H, "x0": x0, "y0": y0, "x1": x1, "y1": y1, "w": x1 - x0, "h": y1 - y0, "conf": conf}


syn = DT.BoardDetections({"boss": [box(375, 500, 150, 120, 0.9)], "enemy": [box(120, 300, 60, 50, 0.8)],
                          "weakpoint": [box(375, 500, 15, 15, 0.6),        # 在 BOSS 框裡
                                        box(540, 500, 15, 15, 0.6),        # BOSS 框右緣外 15u（外擴 20u 內）
                                        box(600, 500, 15, 15, 0.6),        # BOSS 框右緣外 75u
                                        box(120, 300, 15, 15, 0.35),       # 小怪框裡
                                        box(375, 900, 15, 15, 0.9)]}, ok=True)
got = [(round(w["x"]), round(w["y"])) for w in TR.find_universal(a10, "", det=syn)["weakpoints"]]
check("幾何驗證：只留中心在 boss／enemy 框外擴 20u 內的弱點（框裡、外擴邊緣內留；遠離任何怪物的丟）",
      got == [(375, 500), (540, 500), (120, 300)], got)
syn_low = DT.BoardDetections({"boss": [box(375, 500, 150, 120, TR.WP_HOST_MIN - 0.01)], "weakpoint": [box(375, 500, 15, 15, 0.6)]}, ok=True)
check("　宿主框信心低於 WP_HOST_MIN 不算宿主", TR.find_universal(a10, "", det=syn_low)["weakpoints"] == [])

# ================================================================ 3. 我方球上的紫光特效不當傳送洞
b10 = balls_of("200037_010")
check("200037_010：實機第 4 顆球在 (0.4891, 0.2671) 附近（shots.jsonl 紀錄）", math.dist(b10[4], (0.4891, 0.2671)) < 0.01, b10)
# 2026-12-08 預設模型改成 board_v2 後，v2 在這張圖第 4 顆球上已經不認成 warp（問題本身不再重現）；擋掉的邏輯仍要守，
# 所以下面用 board_v1 的偵測結果重播（v1 檔保留）。
# 2026-12-10 預設改成 board_v3：原本只在預設是 board_v2.onnx 時才檢查（v3 下變成永遠成立）。改成 v2、v3 檔在就各自明確檢查，
# 預設模型另外要是其中之一（不能退回 v1）。v3 實測同樣沒有 warp（含 unreliable）。
_ball4w = lambda det: [w for w in det.by_class.get("warp", []) if w["conf"] >= TR.ONNX_WARP_MIN
                       and math.dist((w["x"] * W_, w["y"] * H), (b10[4][0] * W_, b10[4][1] * H)) < 45]
_vw = {}
for _m, _i in ((DT.MODEL_V2, DT.INFO_V2), (DT.MODEL_V3, DT.INFO_V3)):
    if os.path.exists(_m) and os.path.exists(_i):
        _vw[os.path.basename(_m)] = _ball4w(DT.BoardDetector(_m, _i).detect(a10, SM.det_conf()))
check("200037_010：board_v2／board_v3（檔案在的）在第 4 顆球上都沒有 >= ONNX_WARP_MIN 的 warp（不再誤認）",
      bool(_vw) and all(v == [] for v in _vw.values()), _vw)
check(f"200037_010：預設模型（{os.path.basename(DT.MODEL_PATH)}）是上面檢查過的其中一版，第 4 顆球上也沒有 warp",
      os.path.basename(DT.MODEL_PATH) in _vw and _ball4w(V.detect_board(a10, SM.det_conf())) == [],
      (os.path.basename(DT.MODEL_PATH), sorted(_vw)))
det10 = DT.BoardDetector(DT.MODEL_V1, DT.INFO_V1).detect(a10, SM.det_conf())
w10 = [w for w in det10.by_class["warp"] if w["conf"] >= TR.ONNX_WARP_MIN]
check("200037_010（board_v1 重播）：ONNX 在第 4 顆球上認到 warp（信心 0.5～0.72，舊程式會當成傳送洞）",
      any(math.dist((w["x"] * W_, w["y"] * H), (b10[4][0] * W_, b10[4][1] * H)) < 45 and w["conf"] < 0.72 for w in w10), w10)
holes_no = TR.find_universal(a10, STAGE, det=det10)["holes"]
holes_b = TR.find_universal(a10, STAGE, det=det10, balls=b10)["holes"]
check("　不傳 balls：行為不變（仍有那個洞）", len(holes_no) == 1 and holes_no[0].get("src") == "onnx", holes_no)
check("　傳 balls：被擋掉（沒有洞）", holes_b == [], holes_b)
check("　smart.scene(balls=...) 也擋掉", SM.scene(a10, STAGE, balls=b10)[1]["holes"] == [])
check("　balls 給 (x, y, 其他…) 的長元組也可以", TR.find_universal(a10, STAGE, det=det10, balls={n: (x, y, 0.9, "iphone8") for n, (x, y) in b10.items()})["holes"] == [])
hi = DT.BoardDetections({"warp": [dict(w, conf=0.80) for w in det10.by_class["warp"]]}, ok=True)
check("　同一個位置信心 ≥0.72 的 warp 不擋（真傳送洞）", len(TR.find_universal(a10, STAGE, det=hi, balls=b10)["holes"]) == 1)

# plan_smart（loop.py 的入口）有把球位傳進去
_seen = {}
_fu = TR.find_universal


def _spy(*args, **kw):
    _seen.update(kw)
    return _fu(*args, **kw)


class _Dev:
    profile = {"field": FIELD}
    last_png = os.path.join(DIR, "200037_010_before.jpg")
    rect = FULL

    def aspect(self):
        return ROWS["200037_010"]["aspect"]


TR.find_universal = _spy
try:
    SM.plan_smart(_Dev(), {"id": STAGE, "ball_types": {}}, ROWS["200037_010"]["me"], b10)
finally:
    TR.find_universal = _fu
check("plan_smart 把這一回合的球位傳給 find_universal", _seen.get("balls") == b10, _seen.get("balls"))

# 羅亞／其他地形 fixture：真傳送洞不受影響（固定盤面認得時本來就不加 ONNX 洞；stage="" 時走 ONNX 洞，結果也要和不傳 balls 一樣）
for rel in sorted(os.listdir(os.path.join(FX, "terrain"))):
    a_ = V.load(os.path.join(FX, "terrain", rel), FULL)
    bl = {n: (V.ball_x(n, x), y) for n, (x, y, v) in V.find_labels(a_).items()}
    for sid in ("roa", ""):
        det_ = V.detect_board(a_, SM.det_conf())
        x0, x1 = TR.find_universal(a_, sid, det=det_), TR.find_universal(a_, sid, det=det_, balls=bl)
        check(f"terrain/{rel}（stage={sid or '空'}、{len(bl)} 顆球）：傳不傳 balls 洞都一樣（{len(x0['holes'])} 個）",
              x0["holes"] == x1["holes"], (x0["holes"], x1["holes"]))

print("全部通過" if not bad else f"{bad} 項失敗")
sys.exit(1 if bad else 0)
