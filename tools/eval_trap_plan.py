"""
地雷／傷害壁避讓的離線評測（2026-12-10）。只讀硬碟截圖，不碰手機。

資料：.debug_captures/shots/shots.jsonl 裡 stage＝xmas_queen／xmas_king 的出手紀錄（before_jpg＝出手前截圖、me、balls、aspect），
帳號／隊伍從 runs.jsonl 的 start 事件拿（連線多半沒有帳號；兩關都沒有 ball_types，所以球型多半是未知）。

每張圖 ONNX 只推論一次（detector.detect(include_unreliable=True)，門檻＝smart.det_conf()），組成兩份盤面：
- before：by_class 拿掉 mine／damage_wall（＝現在正式跑的行為：v2 下這兩類是不可靠類別，本來就不在 by_class）；
- after ：by_class 再補上 unreliable 裡的 mine／damage_wall（強制啟用；v3 這兩類可靠時本來就在 by_class）。
其他照 smart.plan_smart：targets_in → countdown.attach_countdowns＋mark_threats → find_universal（給 balls）→ ball_kind／stage_priority／hp.read
→ smart.decide。after 盤面和 before 一樣（沒偵測到地雷、傷害壁）時直接沿用 before 的決策（decide 是確定性的）。

量的是「選中的方向」對 after 盤面的地雷／傷害壁接觸：兩種情況用同一個量法——這個方向的完整標稱線
（smart._plan_path，PATH_U 1650u、最多 6 段；球型未知時貫通、反射各算一次取平均）→ smart.nominal 的 mine／dw。
combo 的結果沒有 dw_hits／mine_hits，所以不讀那兩個欄位，一律重算。

用法：
  python3 tools/eval_trap_plan.py                     # 全部（v2 約 1～2 分鐘）
  python3 tools/eval_trap_plan.py --limit 20 --dev iphone8 --stage xmas_queen
  python3 tools/eval_trap_plan.py --model v3          # 等於 MS_BOARD_MODEL=v3（檔案不在照預設順序退回，輸出第一行寫用了哪個模型）
  python3 tools/eval_trap_plan.py --json out.json     # 逐張結果另存
  python3 tools/eval_trap_plan.py --stress            # 合成壓力測試：after 再加 12 個地雷＋左牆、下牆傷害壁（不代表真實關卡）
"""
import argparse
import collections
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT]
SHOTS = os.path.join(ROOT, ".debug_captures", "shots")
STAGES = ("xmas_queen", "xmas_king")
TRAPS = ("mine", "damage_wall")
STRESS_BALL_D = 80.0       # --stress 的合成地雷不放在我方球上（球心距離 < 這個就不放）


def load_rows(stages, devs):
    starts = {}
    try:
        with open(os.path.join(SHOTS, "runs.jsonl"), encoding="utf-8") as fh:
            for l in fh:
                try:
                    r = json.loads(l)
                except ValueError:
                    continue
                if r.get("ev") == "start":
                    starts[(r.get("dev"), r.get("run"))] = r
    except OSError:
        pass
    rows = []
    with open(os.path.join(SHOTS, "shots.jsonl"), encoding="utf-8") as fh:
        for l in fh:
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("stage") not in stages or (devs and r.get("dev") not in devs):
                continue
            if not str(r.get("run", "")).startswith(("20261209", "20261210")):
                continue
            rel = r.get("before_jpg") or f"{r['dev']}/{r['run']}_{int(r['n']):03d}_before.jpg"
            f = os.path.join(SHOTS, rel)
            if os.path.exists(f):
                rows.append(dict(r, _jpg=f, _start=starts.get((r.get("dev"), r.get("run"))) or {}))
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--limit", type=int, default=0, help="最多幾張（0＝全部）")
    ap.add_argument("--dev", action="append", default=[], help="只看這台（可重複）")
    ap.add_argument("--stage", action="append", default=[], help="只看這關（可重複；預設 xmas_queen、xmas_king）")
    ap.add_argument("--model", default="", help="v1／v2／v3（設 MS_BOARD_MODEL）")
    ap.add_argument("--json", default="", help="逐張結果另存的路徑")
    ap.add_argument("--stress", action="store_true",
                    help="壓力測試（合成）：after 盤面另外加上 4×3 格的地雷（半徑 28u，離我方球心 < STRESS_BALL_D 的拿掉）和左牆、下牆整面傷害壁；"
                         "只用來看扣分會不會讓真實盤面變成無解、會不會少踩雷，不代表真實關卡")
    args = ap.parse_args()
    os.environ["MS_USE_ONNX"] = "1"
    os.environ.setdefault("MS_SHOTS_DIR", tempfile.mkdtemp(prefix="ms_shots_"))
    if args.model:
        os.environ["MS_BOARD_MODEL"] = args.model
    from ms.battle import countdown as CD
    from ms.battle import detector as DT
    from ms.battle import hp as HP
    from ms.battle import planner as RP
    from ms.battle import smart as SM
    from ms.battle import tactics as TC
    from ms.battle import terrain as TR
    from ms.battle import view as V
    from ms.core.devices import PROFILES

    rows = load_rows(tuple(args.stage) or STAGES, set(args.dev))
    if args.limit:
        rows = rows[:args.limit]
    stage_of = {}
    for s in STAGES:
        with open(os.path.join(ROOT, "stages", s + ".json"), encoding="utf-8") as fh:
            stage_of[s] = json.load(fh)
    conf = SM.det_conf()
    model = os.path.basename(DT.default().model_path)
    print(f"模型 {model}；{len(rows)} 張（{', '.join(sorted({r['stage'] for r in rows}))}）；門檻 mine "
          f"{conf.get('mine')}、damage_wall {conf.get('damage_wall')}")

    def measure(res, start, targets, kind, aspect, field, land, skills):
        """選中的方向對 land（after）的完整標稱線：地雷、傷害壁接觸（球型未知時貫通、反射平均）。"""
        ks = [kind] if kind in ("pierce", "bounce") else ["pierce", "bounce"]
        mine = dw = 0.0
        for k in ks:
            path = SM._plan_path(start, res["deg"], targets, k, aspect, field, land, skills)
            nm = SM.nominal(start, res["deg"], targets, k, aspect, field, land, skills, path)
            mine += nm.get("mine", 0)
            dw += nm["dw"]
        return mine / len(ks), dw / len(ks)

    out = []
    t0 = time.time()
    for i, r in enumerate(rows):
        a = V.load(r["_jpg"], PROFILES[r["dev"]]["rect"])      # 出手前截圖是整張螢幕：照 plan_smart 用那台的 rect 切出遊戲畫面
        aspect = float(r["aspect"])
        if abs(a.shape[1] / a.shape[0] - aspect) > 0.002:
            print(f"  略過 {r['_jpg']}：圖的長寬比 {a.shape[1] / a.shape[0]:.4f} ≠ 紀錄 {aspect}")
            continue
        dev = r["dev"]
        field = PROFILES[dev]["field"]
        balls = {int(k): tuple(v) for k, v in r["balls"].items()}
        me = int(r["me"])
        stage = stage_of[r["stage"]]
        det = DT.detect(a, conf, include_unreliable=True)
        base = {c: v for c, v in det.by_class.items() if c not in TRAPS}
        forced = dict(base)
        for c in TRAPS:
            forced[c] = list(det.by_class.get(c) or []) + list(det.unreliable.get(c) or [])
        det_b = DT.BoardDetections(base, ok=det.ok, why=det.why, model=det.model, device=det.device)
        det_a = DT.BoardDetections(forced, ok=det.ok, why=det.why, model=det.model, device=det.device)
        targets = SM.targets_in(a, stage["id"], det_b)
        try:
            SM.mark_threats(CD.attach_countdowns(a, targets))
        except Exception:
            pass
        land_b = TR.find_universal(a, stage["id"], det=det_b, balls=balls)
        land_a = TR.find_universal(a, stage["id"], det=det_a, balls=balls)
        if args.stress:
            bx0, bx1, by0, by1 = RP.bounds(aspect, field)
            bpx = [RP.to_u(float(b[0]), float(b[1]), aspect) for b in balls.values()]
            grid = [(bx0 + (bx1 - bx0) * (i + 0.5) / 4, by0 + (by1 - by0) * (j + 0.5) / 3) for i in range(4) for j in range(3)]
            land_a = dict(land_a, mines=list(land_a.get("mines") or []) + [
                {"x": round(x, 1), "y": round(y, 1), "r": 28.0, "v": 0.0} for x, y in grid
                if not any(((x - q[0]) ** 2 + (y - q[1]) ** 2) ** 0.5 < STRESS_BALL_D for q in bpx)],
                damage_walls=list(land_a.get("damage_walls") or []) + [
                {"side": "left", "lo": by0 - RP.BALL_R, "hi": by1 + RP.BALL_R, "v": 0.0},
                {"side": "bottom", "lo": bx0 - RP.BALL_R, "hi": bx1 + RP.BALL_R, "v": 0.0}])
        st = r.get("_start") or {}
        stg = dict(stage, team=st.get("team") or stage.get("team"))
        kind, skills = TC.ball_kind(stg, me, st.get("account") or "", "")
        pri, src = SM.stage_priority(stage)
        try:
            hp = HP.read(a)
        except Exception:
            hp = None
        dec = lambda land: SM.decide([dict(e) for e in targets], land, kind, skills, me, balls, field, aspect,
                                     priority=pri, rule_src=src, hp=hp)
        rb, wb = dec(land_b)
        same = json.dumps(land_a, sort_keys=True) == json.dumps(land_b, sort_keys=True)
        ra, wa = (rb, wb) if same else dec(land_a)
        start = (float(balls[me][0]), float(balls[me][1])) if me in balls else None
        row = {"dev": dev, "stage": r["stage"], "jpg": os.path.relpath(r["_jpg"], SHOTS), "kind": kind or "unknown",
               "mines": len(land_a.get("mines") or ()), "dw_segs": len(land_a.get("damage_walls") or ()), "same_land": same,
               "before": None, "after": None}
        for key, res, why in (("before", rb, wb), ("after", ra, wa)):
            if res and start:
                m, d = measure(res, start, targets, kind, aspect, field, land_a, skills)
                row[key] = {"mode": res["mode"], "deg": res["deg"], "mine": round(m, 2), "dw": round(d, 2)}
            else:
                row[key] = {"mode": None, "why": (why or "")[:200]}
        out.append(row)
        if (i + 1) % 25 == 0:
            print(f"  {i + 1}/{len(rows)}（{time.time() - t0:.0f}s）")

    def summary(sel, label):
        n = len(sel)
        if not n:
            return
        nb = sum(1 for x in sel if x["before"]["mode"] is None)
        na = sum(1 for x in sel if x["after"]["mode"] is None)
        both = [x for x in sel if x["before"]["mode"] and x["after"]["mode"]]
        avg = lambda k, s: sum(x[s][k] for x in both) / len(both) if both else 0.0
        trap = sum(1 for x in sel if x["mines"] or x["dw_segs"])
        changed = sum(1 for x in both if x["before"]["deg"] != x["after"]["deg"])
        print(f"{label:<22} n={n:>3}  有地雷/傷害壁 {trap:>3} 張  無解率 {nb / n:6.1%} → {na / n:6.1%}  "
              f"地雷接觸 {avg('mine', 'before'):.2f} → {avg('mine', 'after'):.2f}  "
              f"傷害壁接觸 {avg('dw', 'before'):.2f} → {avg('dw', 'after'):.2f}  方向改變 {changed}/{len(both)}")

    print(f"\n完成 {len(out)} 張，{time.time() - t0:.0f}s。before＝正式行為（不看地雷／傷害壁）；after＝強制啟用 mine／damage_wall"
          + ("＋合成壓力盤面（--stress）" if args.stress else "") + "。"
          "接觸次數都是選中方向的完整標稱線對 after 盤面算的。")
    summary(out, "全部")
    for d in sorted({x["dev"] for x in out}):
        summary([x for x in out if x["dev"] == d], f"裝置 {d}")
    for s in sorted({x["stage"] for x in out}):
        summary([x for x in out if x["stage"] == s], f"關卡 {s}")
    modes = collections.Counter(x["after"]["mode"] or "無解" for x in out)
    print("after 的模式：" + "、".join(f"{k} {v}" for k, v in modes.most_common()))
    for m in sorted({x["after"]["mode"] for x in out if x["after"]["mode"]}):
        summary([x for x in out if x["after"]["mode"] == m], f"模式 {m}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print(f"逐張結果：{args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
