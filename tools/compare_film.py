"""
用真實飛行路線比較引擎：從出手開始，預測的路線跟真的球一樣走多遠才差超過 TOL px。只讀檔，不碰手機。
  python3 tools/compare_film.py [舊的 route_planner.py]
球型、能力是看影片確認過的（BALLS）；沒確認的不比。碰到隊友、敵人停頓不影響位置，所以不看時間只看路線。
兩種球用同樣的規則（2026-12-01 更正：第一版沒有這兩條，反射型的 19% 因此太低）：
  1. 錄影開頭球不在起點（球早就在飛）：整發不比，會印出來。
  2. 沒有反傳送的球被洞吸住（影片裡從另一個洞出來）：只比到那裡。引擎不會算從哪裡出來。
     只停在洞旁邊、沒有從另一個洞出來的照樣比，並列成「不明」。
  3. 沒有反轉送牆的球碰到轉送牆、從圓盤出來（影片裡從轉送牆旁邊跳到圓盤旁邊）：只比到那裡，理由同上。
最後也印「這些規則都不用」的比例。同樣的規則才能互相比較：加規則以後的比例變高，不代表引擎變準。
  --run 開頭,開頭   只比這幾場（run 的開頭，例如 20261201-1720）
"""
import importlib.util
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tools"))
import battle_view as V  # noqa: E402
import film_frames as FF  # noqa: E402
import route_planner as NEW  # noqa: E402
import shot_log as L  # noqa: E402
import terrain as T  # noqa: E402

TOL = 30.0
# A28 第 1 顆有反方塊：165521_009 直線穿過出手前就看得到的方塊；第 2 顆沒有（165521_006 撞方塊彈開 3 次）。
# A28 第 3 顆有反方塊：165521_003（用了 SS）直線穿過右排兩塊；164614_001（沒用 SS）直線穿過中間那排的右上角
# 反轉送牆（"wall"）：只有 A28 第 2 顆有（4 次照常反彈）；A28 第 1 顆 5 次、第 3 顆 4 次都從圓盤出來。A01 還不知道（"wall?"），路線先當成沒有，另外列出來。
BALLS = {("iphone7", 1): ("pierce", ("warp", "block")), ("iphone7", 2): ("pierce", ("warp", "wall")), ("iphone7", 3): ("bounce", ("block",)),
         ("iphone8", 1): ("pierce", ("wall?",)), ("iphone8", 3): ("bounce", ("warp", "wall?"))}
# 球型跟著帳號的隊伍走，不是跟著手機（2026-12-02 起每場的開始紀錄有 account）。舊紀錄沒有帳號：iPhone 7 一直是 A28、iPhone 8 是 A01。
# 換帳號前要先看影片確認那個帳號每一顆的球型，加進 BY_ACCOUNT；沒確認的帳號一發都不比（不會默默用錯球型）。
BY_ACCOUNT = {"A28": {k[1]: v for k, v in BALLS.items() if k[0] == "iphone7"},
              "A01": {k[1]: v for k, v in BALLS.items() if k[0] == "iphone8"},
              # 2026-12-05 A28 隊伍 3（使用者說全反射）：看影片確認 第 1 顆 20261205-174357_001 在左牆和敵人邊緣來回反彈、
              # 第 2 顆 174038_002／173155_002 撞到小怪彈開；第 3 顆和第 1 顆同一隻角色。能力（反方塊、反傳送）沒確認，當成沒有（無陷阱關用不到）
              "A28/隊伍3": {1: ("bounce", ()), 2: ("bounce", ()), 3: ("bounce", ())},
              # 2026-12-06 A01 隊伍 1 全反射、隊伍 2 全貫通（使用者說的，和 stages/lib_notrap.json 的 ball_types 同一份）；能力當成沒有
              "A01/隊伍1": {1: ("bounce", ()), 2: ("bounce", ()), 3: ("bounce", ())},
              "A01/隊伍2": {1: ("pierce", ()), 2: ("pierce", ()), 3: ("pierce", ())}}
OLD_DEV_ACCOUNT = {"iphone7": "A28", "iphone8": "A01"}


def account_code(path: str) -> str:
    """「1 羈絆主力/A28 (010160767)」→「A28」。"""
    import re
    m = re.search(r"/([AB]\d+)\b", path or "")
    return m.group(1) if m else ""


def run_accounts() -> Dict[str, str]:
    """{場次: 帳號代號}，從 runs.jsonl 的開始紀錄讀；沒寫帳號的場次不列（用 OLD_DEV_ACCOUNT）。"""
    marks, _ = L.read_jsonl(os.path.join(L.DIR, L.RUNS))
    # 有寫隊伍的場次記成「帳號/隊伍」（2026-12-05 起 A28 改用隊伍 3），BY_ACCOUNT 沒有這個鍵就一發都不比
    return {m["run"]: account_code(m.get("account", "")) + (f"/{m['team']}" if m.get("team") else "")
            for m in marks if m.get("ev") == "start" and m.get("account")}


def ball_of(r: Dict[str, Any], accts: Dict[str, str]) -> Any:
    acc = accts.get(r["run"]) if r["run"] in accts else OLD_DEV_ACCOUNT.get(r["dev"], "")
    return BY_ACCOUNT.get(acc, {}).get(r["me"])
A = 750 / 1334
NEAR = 40.0              # 錄影開頭（前 5 張）看得到球時，要離起點這麼近
SUCK_R, SUCK_N = 60.0, 4  # 離洞中心這麼近、過了這麼多張＝停在洞旁邊（還要從另一個洞出來才算被吸住）
GATE_R, GATE_JUMP, GATE_STAY, GATE_WAIT = 40.0, 250.0, 0.2, 0.4   # 碰到轉送牆：離牆這麼近、跳到圓盤至少這麼遠、在牆邊停這麼久、這麼快出現
SHORT = 200.0            # 能比的路程不到這麼多（或不到 5 個點）：太短，另外列出，不算進比例

SHORT_TEXT = "路程太短或點太少"            # 看不清楚或追不到：驗證時算失敗
QUICK_TEXT = "很快進洞或碰到轉送牆"        # 照規則本來就只比到這裡：驗證時另外設上限
TURN_STEP, TURN_DEG = 30.0, 35.0          # 數真的轉彎：每 30 u 取一點，方向變超過 35° 算一次


def turns(pts):
    """這段路線真的轉了幾次彎（撞牆或撞敵人）。pts：[(x, y)]。"""
    keep = []
    for p in pts:
        if not keep or math.dist(keep[-1], p) >= TURN_STEP:
            keep.append(p)
    n = 0
    for a, b, c in zip(keep, keep[1:], keep[2:]):
        d1 = math.atan2(b[1] - a[1], b[0] - a[0])
        d2 = math.atan2(c[1] - b[1], c[0] - b[0])
        if abs((math.degrees(d2 - d1) + 180) % 360 - 180) > TURN_DEG:
            n += 1
    return n


def along(path, pts):
    """照順序沿著預測路線往前找每個真實的點；回第一次差超過 TOL 之前走了多遠、總共看得到多遠（都用真實的點算）。"""
    seg, pos, ok, total, last = 0, 0.0, 0.0, 0.0, None
    good = True
    for q in pts:
        if last:
            total += math.dist(last, q)
        last = q
        if not good:
            continue
        best = None
        for i in range(seg, min(seg + 3, len(path) - 1)):       # 一張最多轉兩次彎
            (ax, ay), (bx, by) = path[i], path[i + 1]
            dx, dy = bx - ax, by - ay
            n = dx * dx + dy * dy
            t = 0.0 if n < 1e-9 else min(1.0, max(0.0, ((q[0] - ax) * dx + (q[1] - ay) * dy) / n))
            d = math.hypot(ax + t * dx - q[0], ay + t * dy - q[1])
            if d <= TOL and (i > seg or t >= pos - 0.15) and (best is None or d < best[0] - 5):
                best = (d, i, t)
        if best is None:
            good = False
        else:
            seg, pos, ok = best[1], best[2], total
    return ok, total


def in_start(track, st):
    """錄影開頭球是不是在起點：前 5 張看得到的都要在起點附近。一張都看不到就不能確定，也當成不是。"""
    t0 = FF.start(track)
    head = [p for p in track["pts"] if p[1] - t0 < 5 * FF.FR - FF.EPS]
    return bool(head) and all(math.dist(p[2:4], st) <= NEAR for p in head)


def sucked(pts, holes):
    """pts：[[張, 秒, x, y, 相似度]]。回 (被吸住的是第幾個點, 沒有證據的停頓第幾張)；沒有就是 (None, [])。
    被吸住＝停在洞旁邊之後，下一次出現在「另一個洞」旁邊。只停在洞旁邊不算（2026-12-01 審查：#9 吃愛心、#16 出手前都會停）。"""
    maybe, i = [], 0
    while i < len(pts):
        near = [h for h in holes if math.dist(pts[i][2:4], (h["x"], h["y"])) <= SUCK_R]
        if not near:
            i += 1
            continue
        h = min(near, key=lambda h: math.dist(pts[i][2:4], (h["x"], h["y"])))
        c = (h["x"], h["y"])
        e = next((n for n in range(i, len(pts)) if math.dist(pts[n][2:4], c) > SUCK_R), len(pts))
        end = pts[e] if e < len(pts) else pts[-1]
        stay = pts[i:e]                           # 停在洞旁邊要有兩張以上的畫面，只看到一張就不見的不能算
        if stay[-1][1] - stay[0][1] >= SUCK_N * FF.FR - FF.EPS:
            if e < len(pts) and any(math.dist(end[2:4], (o["x"], o["y"])) <= SUCK_R and math.dist(c, (o["x"], o["y"])) > 2 * SUCK_R
                                    for o in holes if o is not h) and math.dist(end[2:4], pts[e - 1][2:4]) > 2 * SUCK_R:
                return i, maybe
            maybe.append(pts[i][0])
        i = e
    return None, maybe


def gated(pts, walls, discs):
    """回 (碰到轉送牆、從圓盤出來的是第幾個點, 不確定的第幾張)；沒有就是 (None, [])。
    要三件都看到才算：在轉送牆旁邊停了一下（GATE_STAY 秒）、很快（GATE_WAIT 秒內）、出現在圓盤旁邊，而且跳了很遠。
    只有中間一大段看不到的，可能是自己飛過去的：不確定，照樣比（2026-12-01 審查）。"""
    unsure = []
    x0, x1, y0, y1 = NEW.bounds(A)
    near = {"left": lambda x, y: (x - x0, y), "right": lambda x, y: (x1 - x, y), "top": lambda x, y: (y - y0, x), "bottom": lambda x, y: (y1 - y, x)}
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        if math.dist(a[2:4], b[2:4]) > GATE_JUMP and any(math.dist(b[2:4], (d["x"], d["y"])) <= SUCK_R for d in discs):
            for side, lo, hi in walls:
                gap, at = near[side](*a[2:4])
                if gap <= GATE_R and lo - GATE_R <= at <= hi + GATE_R:
                    j = i
                    while j > 0 and math.dist(pts[j - 1][2:4], a[2:4]) <= 15 and not FF.far(pts[j - 1], pts[j], 3):
                        j -= 1
                    if a[1] - pts[j][1] >= GATE_STAY and b[1] - a[1] <= GATE_WAIT:
                        return i, unsure
                    unsure.append(a[0])
                    break
    return None, unsure


def length(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def main():
    args, only = list(sys.argv[1:]), None
    if "--run" in args:
        k = args.index("--run")
        only = tuple(args[k + 1].split(","))
        del args[k:k + 2]
    evaluate(only, args[0] if args else "")


def evaluate(only=None, old_file="", drop=()):
    """比較並印出來。回 (tot, 每一發的說明)：tot[規則, 球型, 引擎或「看」「發」]；說明＝{(場次, 第幾發): 文字}。
    drop：{(場次, 第幾發)}，錄影不合格、不能算進比例的。"""
    mods, each = [("新", NEW)], {}
    if old_file:
        sp = importlib.util.spec_from_file_location("old_planner", old_file)
        old = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(old)
        mods.insert(0, ("舊", old))
    rows = [r for r in map(L.fixed, L.read_jsonl(os.path.join(L.DIR, L.FILE))[0]) if r.get("film")]   # 壞掉的行由 freeze_eval 擋
    accts = run_accounts()
    tot, skip, short, maybe, unknown, none, wrong, unsure, lost = {}, [], [], [], [], [], [], [], []       # tot[規則, 球型, 引擎或「看」「發」]
    for q, r in enumerate(rows):
        if only and not r["run"].startswith(only):
            continue
        fn = os.path.join(L.DIR, r["film"])[:-4] + ".track.json"
        me = ball_of(r, accts)
        each[r["run"], r["n"]] = "不知道球型" if not me else "沒有路線資料" if not os.path.exists(fn) else ""
        if (r["run"], r["n"]) in drop:
            each[r["run"], r["n"]] = "錄影不合格"
            wrong.append(f"#{q}")
            continue
        if not me:
            unknown.append(q)
            continue
        if not os.path.exists(fn):
            none.append(q)
            continue
        kind, skills = me
        if str(r["me"]) not in (r.get("seen") or {}):
            lost.append(q)
            each[r["run"], r["n"]] = "起點不明"
            continue
        x0, y0 = r["seen"][str(r["me"])][:2]
        st = (x0 * 750, y0 * 1334)
        track = FF.read(fn)
        if (track.get("quality") or {}).get("bad"):
            wrong.append(f"#{q}（{track['quality']['bad']}）")
            each[r["run"], r["n"]] = "錄影時間有問題：" + track["quality"]["bad"]
            continue
        ok_start = in_start(track, st)
        raw = FF.between(track, 5, 190)
        k = next((i for i, p in enumerate(raw) if math.dist(p[2:4], st) > 25), None)
        if k is None:
            none.append(q)
            each[r["run"], r["n"]] = "沒有追到飛行"
            continue
        # 只比到第一次「看不到 3 張以上、而且球移動了」為止：中間可能轉過好幾次彎，不能說預測錯。
        # 沒有反傳送的球從洞裡出來也是跳一大段，但那不是看不到，所以先找被吸住的地方
        if not r.get("before_jpg") or not os.path.exists(os.path.join(L.DIR, r["before_jpg"])):
            none.append(q)                       # shot_log.prune 清掉舊截圖：看不到地形和敵人，這一發不比（2026-12-05 審查）
            each[r["run"], r["n"]] = "出手前的截圖已清掉"
            continue
        img = V.load(os.path.join(L.DIR, r["before_jpg"]), (0, 0, 1, 1))
        land = T.complete(T.find(img), r["stage"])
        boss = V.find_boss(img, r["stage"])
        foes = r["enemies"] + ([dict(boss, boss=True)] if boss and not any(e.get("boss") for e in r["enemies"]) else [])
        part = [raw[k]]
        for a, b in zip(raw[k:], raw[k + 1:]):
            if FF.far(a, b, 3) and math.dist(a[2:4], b[2:4]) > 60:
                break
            part.append(b)
        hole, mb = (None, []) if "warp" in skills else sucked(raw[k:], land["holes"])
        gate, gb = (None, []) if "wall" in skills else gated(raw[k:], land.get("walls", ()), land.get("discs", ()))
        maybe += [f"#{q} 第 {f} 張" for f in mb]
        unsure += [f"#{q} 第 {f} 張" for f in gb]
        if "wall?" in skills and gate is not None:
            unsure.append(f"#{q}（這顆球有沒有反轉送牆還不知道）")
        stop = min((x for x in (hole, gate) if x is not None and x < len(part)), default=None)
        cut = part if stop is None else part[:stop + 1]
        paths = {}
        for name, mod in mods:
            kw = {"land": land, "skills": skills} if mod is NEW else {}
            paths[name] = [NEW.to_u(x, y, A) for x, y in mod.trace((x0, y0), r["deg"], foes if mod is NEW else r["enemies"], kind, A, 60, path_u=6000, **kw)]
        text, quick = "", False
        for rule, pts in (("規則", cut), ("全部", part)):
            pts = [tuple(p[2:4]) for p in pts]
            far = length([st] + pts)
            if rule == "規則" and not ok_start:
                skip.append(q)
                continue
            if len(pts) < 5 or far < SHORT:
                if rule == "規則":
                    short.append(f"#{q}（{far:.0f} u{'，' + QUICK_TEXT if stop is not None else ''}）")
                    quick = stop is not None
                continue
            res = {name: along(path, [st] + pts)[0] for name, path in paths.items()}
            for name, v in res.items():
                tot[rule, kind, name] = tot.get((rule, kind, name), 0.0) + v
            tot[rule, kind, "看"] = tot.get((rule, kind, "看"), 0.0) + far
            tot[rule, kind, "發"] = tot.get((rule, kind, "發"), 0) + 1
            tot[rule, kind, "彎"] = tot.get((rule, kind, "彎"), 0) + turns([st] + pts)
            if rule == "規則":
                text = ("，".join(f"{nm}引擎準 {v:.0f} u" for nm, v in res.items()) + f"（能比的 {far:.0f} u"
                        + (f"，第 {raw[k + stop][0]} 張{'被洞吸住' if stop == hole else '碰到轉送牆'}，後面 {length([tuple(p[2:4]) for p in part[stop:]]):.0f} u 不比）" if stop is not None else "）"))
        each[r["run"], r["n"]] = text or ("起點不對" if not ok_start else QUICK_TEXT if quick else SHORT_TEXT)
        print(f"#{q} {r['dev']} {r['run'][-6:]}-{r['n']} 球{r['me']} {'貫通' if kind == 'pierce' else '反射'} {r['deg']:.0f}°"
              f"（{land.get('board', '不認得的盤面')}，BOSS {boss['name'] if boss else '沒有'}）：{text or '不算進比例（見下面）'}")
    ls = lambda v: "、".join(v if v and isinstance(v[0], str) else [f"#{q}" for q in v]) or "沒有"
    print(f"\n起點不明：{ls(lost)}\n錄影開頭球不在起點：{ls(skip)}\n路程太短或點太少：{ls(short)}\n錄影時間有問題：{ls(wrong)}\n可能碰到轉送牆，但看不清楚（照樣比，不明）：{ls(unsure)}\n停在洞旁邊但沒有從另一個洞出來（照樣比，不明）：{ls(maybe)}"
          f"\n還不知道球型（沒有比）：{ls(unknown)}\n沒有路線資料或沒有追到飛行：{ls(none)}")
    for rule, zh0 in (("規則", "照上面的規則"), ("全部", "這些規則都不用")):
        for kind, zh in (("pierce", "貫通"), ("bounce", "反射")):
            far = tot.get((rule, kind, "看"), 0.0)
            print(f"{zh0}：{zh} {tot.get((rule, kind, '發'), 0)} 發、{far:.0f} u；預測正確："
                  + ("，".join(f"{nm} {tot[rule, kind, nm]:.0f} u（{tot[rule, kind, nm] / far:.0%}）" for nm, _ in mods) if far else "沒有資料"))
    return tot, each


if __name__ == "__main__":
    main()
