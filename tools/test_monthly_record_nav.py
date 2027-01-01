"""每月第一次登入的「本月的紀錄」彈窗（2027-01-01 iPhone 8 A09 真圖重新辨識）：只按 OK，之後回主選單；沒有 OK、字不齊不算。"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tools"), ROOT]
for _k in ("MS_LOCK_DIR", "MS_SHOTS_DIR"):
    os.environ[_k] = tempfile.mkdtemp()
import no_phone  # noqa: E402
no_phone.install()
from ms.screens import common as S  # noqa: E402
from ms.screens import event as E  # noqa: E402
from ms.screens import fruit_top10 as TP  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print("ok  " if cond else "FAIL", name, "" if cond else detail)
    FAILS.extend([] if cond else [name])


def rd(p):
    d = json.load(open(os.path.join(ROOT, "tools", "fixtures", p), encoding="utf-8"))
    return d if isinstance(d, list) else d["items"]


drop = lambda it, *w: [i for i in it if not any(x in i["text"] for x in w)]
NEW = rd("monthly_record/iphone8_0101.vision.json")
for n, it in (("2027-01-01", NEW), ("2026-11-07", rd("gacha_signin/record_page_tutorial.vision.json"))):
    check(f"{n} 真圖：認成 info_popup", S.classify(it) == "info_popup", S.classify(it))
check("沒讀到 OK、只有標題：不算", S.classify(drop(NEW, "OK")) == "menu_other" and S.classify(drop(NEW, "確認目前")) == "menu_other")
check("多了購買字樣：照樣是危險畫面", S.classify(NEW + [{"text": "購買", "x": .5, "y": .6}]) == "danger")
PAGE = drop(NEW, "本月的紀錄", "確認目前", "OK")       # 手動重建：關掉彈窗後的紀錄頁
mem0 = lambda: {"acc": {"target": dict(E.STAGES["temple_gensei"]), "key": "x", "resume_risk": False}}
for n, mod in (("神殿", E.TEMPLE), ("活動", E), ("讀 TOP10", TP)):
    act = mod.step(mod.classify(NEW), NEW, mem0())
    check(f"{n}：點 OK（不是推薦任務或分頁）", act["kind"] == "tap" and abs(act["x"] - .5) < .02 and abs(act["y"] - .66) < .02, act)
    mem, acts = mem0(), []
    for _ in range(12):
        acts.append(mod.step(mod.classify(PAGE), PAGE, mem))
    taps = [a for a in acts if a["kind"] == "tap"]
    check(f"{n}：關掉後只點底部「主選單」", taps and all(a["x"] < .15 and a["y"] > .95 for a in taps) and not any(a["kind"] == "stop" for a in acts), acts)
mem = mem0()
act = S.step("info_popup", NEW, mem) if hasattr(S, "step") else S.common_step("info_popup", NEW, mem)
check("刷羈絆共用規則：點 OK", act["kind"] == "tap" and abs(act["y"] - .66) < .02, act)
print("全部通過" if not FAILS else f"失敗 {FAILS}")
sys.exit(bool(FAILS))
