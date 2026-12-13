"""hud_v1（ms/battle/hud.py：戰鬥隊伍列四張卡的雙頭小 CNN）離線測試。不碰手機。

圖都是真實截圖（tools/fixtures）。真值表在 tools/vision/hud_labels.py：
- FIXTURE_SS：tools/test_ss_all.SS_TRUTH 的 ss_1211 那 10 張（亮＝白字 OK＋紅圈數字＝ok1、沒亮＝none、GO!＝不准是 ok1／ok2）。必須 100%。
- FIXTURE_SS_EXTRA：coop 兩張（黃字 OK＝ok2）、bond 130（四張 OK＋紅圈）。
- FIXTURE_TURN：tools/test_battle_rules.py 用的輪到誰真實圖（fruit_1211、live1125、demo 121814）。
ss_1211、coop、fruit_1211 都在 manifest 的 test split（模型沒訓練過）；live1125 103923、demo 121814 在 train（只算健全檢查）。

另外：執行期裁切＝訓練裁切（ml_work 在的話比對）、MS_USE_HUD_ONNX=0、模型不在／壞掉／圖讀不到都回 None 不丟例外、
armed 門檻的安全規則、不 import torch、速度（四格裁切＋推論中位數 ≤ 5 ms；機器忙時只警告不算失敗）。
"""
import io
import json
import os
import shutil
import statistics
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools", "vision")]
os.environ["MS_USE_HUD_ONNX"] = "1"
from PIL import Image  # noqa: E402

import hud_labels as L  # noqa: E402
from ms.battle import hud as H  # noqa: E402
from ms.battle import turn as TV  # noqa: E402
from ms.core.devices import PROFILES  # noqa: E402

FX = os.path.join(ROOT, "tools", "fixtures")
bad = 0


def check(name, ok, info=""):
    global bad
    bad += not ok
    print(("✅ " if ok else "❌ ") + name + ("" if ok else f"：{info}"))


# ---------- 載入、說明檔 ----------
c = H.default()
check("hud_v1 載入成功（enabled）", H.enabled() and c._load(), c.why)
info = json.load(open(H.INFO_PATH, encoding="utf-8"))
cs = info["crop_spec"]
check("crop_spec 的 badge_x／badge_y 和 turn.BADGE_X／BADGE_Y 一樣",
      list(cs["badge_x"]) == list(TV.BADGE_X) and {d: v["badge_y"] for d, v in cs["devices"].items()} == dict(TV.BADGE_Y), cs)
check("crop_spec 的 rect／aspect 和 devices.PROFILES 一樣",
      all(list(cs["devices"][d]["rect"]) == list(PROFILES[d]["rect"]) and abs(cs["devices"][d]["aspect"] - PROFILES[d]["aspect"]) < 1e-9
          for d in TV.BADGE_Y))
check("類別順序", tuple(info["classes"]["turn"]) == H.TURN_CLASSES and tuple(info["classes"]["ss"]) == H.SS_CLASSES)
import ast  # noqa: E402
_mods = set()
for _n in ast.walk(ast.parse(open(os.path.join(ROOT, "ms", "battle", "hud.py"), encoding="utf-8").read())):
    if isinstance(_n, ast.Import):
        _mods |= {a.name.split(".")[0] for a in _n.names}
    elif isinstance(_n, ast.ImportFrom) and _n.module:
        _mods.add(_n.module.split(".")[0])
check("執行期只 import onnxruntime／numpy／PIL／標準庫（沒有 torch、不 import ms.core.devices）",
      "torch" not in _mods and not any(m.startswith("ms.core") for m in _mods) and _mods <= {
          "io", "json", "os", "threading", "time", "typing", "ms", "numpy", "onnxruntime", "PIL"}, _mods)

# ---------- SS：ss_1211（必須 100%）＋其他 ----------
frames = {}
for key, table in (("ss_1211", L.FIXTURE_SS), ("SS 其他", L.FIXTURE_SS_EXTRA)):
    for rel, (dev, want) in table.items():
        fr = H.classify(os.path.join(FX, rel), dev)
        frames[rel] = fr
        got = [fr.ss(k) for k in (1, 2, 3, 4)] if fr else None
        ok = bool(got) and all((g not in ("ok1", "ok2")) if w == "go" else g == w for g, w in zip(got, want))
        check(f"{key} {rel}（{dev}）：{list(want)}", ok, (got, [fr.slot(k).ss_probs for k in (1, 2, 3, 4)] if fr else c.why))
go = frames.get("ss_1211/iphone8_go_overlay_0921.jpg")
print(f"   GO! 那格（第 4 張）：ss={go.ss(4) if go else None}，機率 {go.slot(4).ss_probs if go else None}")

# ---------- turn ----------
for rel, (dev, want) in L.FIXTURE_TURN.items():
    fr = H.classify(os.path.join(FX, rel), dev)
    if fr is None:
        check(f"turn {rel}", False, c.why)
        continue
    got = [fr.turn(k) for k in (1, 2, 3, 4)]
    exp_act = want.index("active") + 1 if "active" in want else None
    exp_think = [k for k, w in enumerate(want, 1) if w == "thinking"]
    check(f"turn {rel}（{dev}）：{list(want)}；active_slot={exp_act}",
          got == list(want) and fr.active_slot() == exp_act and all(k in fr.thinking_slots() for k in exp_think),
          (got, fr.active_slot(), fr.thinking_slots(), [fr.slot(k).turn_probs for k in (1, 2, 3, 4)]))

# ---------- 執行期裁切＝訓練裁切（ml_work 不在 git 裡；沒有就跳過）----------
man = os.path.join(ROOT, "ml_work", "hud", "manifest.jsonl")
if os.path.exists(man):
    import numpy as np
    want_frames = {os.path.join("tools", "fixtures", r) for r in list(L.FIXTURE_SS) + list(L.FIXTURE_SS_EXTRA)}
    by = {}
    for r in L.read_manifest(man):
        if r["frame"] in want_frames:
            by.setdefault((r["frame"], r["device"]), {})[r["slot"]] = r["crop"]
    worst, diff_pred = 0.0, []
    for (frame, dev), slots in by.items():
        rt = c.crops(os.path.join(ROOT, frame), dev)
        mc = [Image.open(os.path.join(ROOT, slots[k])).convert("RGB") for k in sorted(slots)]
        for k in sorted(slots):
            worst = max(worst, float(np.abs(np.asarray(rt[k - 1], dtype=float) - np.asarray(mc[k - 1], dtype=float)).mean()))
        (t1, s1), (t2, s2) = c.probs([rt[k - 1] for k in sorted(slots)]), c.probs(mc)
        if (t1.argmax(1) != t2.argmax(1)).any() or (s1.argmax(1) != s2.argmax(1)).any():
            diff_pred.append(frame)
    check(f"執行期裁切和 ml_work/hud/crops 一樣（{len(by)} 張圖，平均差最多 {worst:.2f} 灰階，只是 JPEG 雜訊）", by and worst < 8.0, worst)
    check("執行期裁切和訓練裁切的預測一模一樣", by and not diff_pred, diff_pred)
else:
    print("⏭  沒有 ml_work/hud/manifest.jsonl，跳過裁切比對")

# ---------- 輸入格式 ----------
p = os.path.join(FX, "ss_1211/iphone8_lit_ok10_0921.jpg")
im = Image.open(p)
buf = io.BytesIO()
im.save(buf, "PNG")
a, b, d = H.classify(p, "iphone8"), H.classify(im, "iphone8"), H.classify(buf.getvalue(), "iphone8")
check("路徑、PIL、PNG bytes 結果一樣", a and b and d and a.to_dict()["ss"] == b.to_dict()["ss"] == d.to_dict()["ss"]
      and a.slot(1).ss_probs == b.slot(1).ss_probs)
check("HudFrame.ms 有值", a is not None and a.ms > 0)
check("iPad 已裁好的遊戲畫面（750 寬、寬高比＝遊戲畫面）用整張當 rect",
      c.game_rect((750, 1282), "ipad") == (0.0, 0.0, 1.0, 1.0) and c.game_rect((1200, 838), "ipad") == tuple(PROFILES["ipad"]["rect"]))
check("讀不到的圖、壞掉的 bytes、不認得的裝置 → None（不丟例外）",
      H.classify(os.path.join(FX, "no_such_file.png"), "iphone8") is None and H.classify(b"not an image", "iphone8") is None
      and H.classify(p, "pixel9") is None)

# ---------- 開關、模型不在 ----------
os.environ["MS_USE_HUD_ONNX"] = "0"
check("MS_USE_HUD_ONNX=0 → classify 回 None、enabled() False", H.classify(p, "iphone8") is None and H.enabled() is False)
os.environ["MS_USE_HUD_ONNX"] = "1"
check("MS_USE_HUD_ONNX 改回 1 → 又可以用", H.classify(p, "iphone8") is not None)
tmp = tempfile.mkdtemp()
try:
    miss = H.HudClassifier(os.path.join(tmp, "missing.onnx"))
    check("模型檔不在 → None，不丟例外，記住原因", miss.classify(p, "iphone8") is None and "missing.onnx" in miss.why, miss.why)
    shutil.copy(H.MODEL_PATH, os.path.join(tmp, "x.onnx"))
    open(os.path.join(tmp, "x.json"), "w").write("{broken")
    check("說明檔壞掉 → None", H.HudClassifier(os.path.join(tmp, "x.onnx")).classify(p, "iphone8") is None)
    open(os.path.join(tmp, "y.onnx"), "wb").write(b"garbage")
    shutil.copy(H.INFO_PATH, os.path.join(tmp, "y.json"))
    check("模型檔壞掉 → None", H.HudClassifier(os.path.join(tmp, "y.onnx")).classify(p, "iphone8") is None)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ---------- 安全規則（合成機率，不靠模型）----------
th = dict(info["thresholds"])


def frame_of(ss_p, turn_ps=None):
    turn_ps = turn_ps or [(0.0, 0.0, 1.0)] * 4
    return H.HudFrame([H.HudSlot(k, turn_ps[k - 1], ss_p) for k in (1, 2, 3, 4)], "iphone8", th, 0.0)


g = th["armed_guard"]
check(f"armed 機率 ≥ armed_guard（{g}）→ 'armed'，就算 ok1 最高", frame_of((0.0, 1 - g, 0.0, g)).ss(1) == "armed")
check("armed 機率略低於門檻、ok1 很高 → ok1", frame_of((0.0, 1 - g * 0.5, 0.0, g * 0.5)).ss(1) == "ok1")
check("ok1／ok2 拉鋸（信心不夠）→ None", frame_of((0.0, 0.5, 0.5, 0.0)).ss(1) is None)
two = [(0.95, 0.0, 0.05), (0.94, 0.0, 0.06), (0.0, 0.0, 1.0), (0.0, 0.0, 1.0)]
one = [(0.0, 0.0, 1.0), (0.97, 0.0, 0.03), (0.0, 0.0, 1.0), (0.0, 0.0, 1.0)]
check("兩張都像 active → active_slot None（不猜）", frame_of((1, 0, 0, 0), two).active_slot() is None)
check("只有一張很像 active → 那一張", frame_of((1, 0, 0, 0), one).active_slot() == 2)

# ---------- 速度 ----------
slow = []
for dev, rel in (("iphone8", "ss_1211/iphone8_lit_ok10_0921.jpg"), ("iphone8", "coop/iphone8_battle_ss_badge.jpg"),
                 ("ipad", "ss_1211/ipad_lit_ok7_0922.jpg"), ("main16pm", "turn/fruit_1211/main16pm_ok_active_slot4.jpg")):
    img = Image.open(os.path.join(FX, rel)).convert("RGB")
    for _ in range(20):
        c.classify(img, dev)
    ts = []
    for _ in range(200):
        t0 = time.perf_counter()
        c.classify(img, dev)
        ts.append((time.perf_counter() - t0) * 1000)
    med = statistics.median(ts)
    print(f"   速度 {dev} {img.size[0]}x{img.size[1]}：中位數 {med:.2f} ms（200 次）")
    if med > 5.0:
        slow.append((dev, round(med, 2)))
if slow:
    print(f"⚠️  速度超過 5 ms（機器忙時會這樣，只警告）：{slow}")
else:
    print("✅ 速度：四種尺寸中位數都 ≤ 5 ms")

print(f"\n{'全部通過' if not bad else f'{bad} 項失敗'}")
sys.exit(1 if bad else 0)
