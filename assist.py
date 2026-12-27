"""
協助模式（B 方案）：腳本提出每一發的建議，使用者在指揮艙確認或修改後才出手。

每一發都記錄「盤面 → 提案 → 使用者決定 → 結果」，之後拿來修正戰術規則與路線計算。

與指揮艙的約定（兩個 JSON 檔，都在專案根目錄）：
  assist_state.json     本程式寫，指揮艙讀。
  assist_decision.json  指揮艙寫，本程式讀。格式：
    {"turn": <state.turn>, "action": "fire"|"skip_manual"|"revive"|"retreat"|"stop",
     "deg": 角度(0=右, 90=上), "ss": true/false, "ball": [x,y](正規化，可省略), "tag": "殺遺言", "note": ""}

用法：
  python3 assist.py                 從選關開始（導航、選幫手、開 4200）
  python3 assist.py --in-battle     已經在戰鬥中，直接從目前回合開始
  python3 assist.py --dry-run IMG [IMG...]   離線：用截圖測試提案與紀錄，不碰手機
"""
import json
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, "tools"))

STATE_PATH = os.path.join(BASE, "assist_state.json")
DECISION_PATH = os.path.join(BASE, "assist_decision.json")
STAGE_PROFILE = os.path.join(BASE, "stages", "reizetsu_agitator.json")
SS_X = [0.112, 0.304, 0.493, 0.680]   # 戰鬥畫面下方頭像中心（10/28 實測）
SS_Y = 0.76
W, H = 552, 1200                       # 路線計算用的座標系
MAX_REVIVES = 2                        # 使用者規定：單場最多吃 2 次奇蹟罐
TAGS = ["殺遺言", "殺即死怪", "回血", "打弱點", "卡點", "閃雷射", "開增益", "吃光子", "其他"]


# ---------- 小工具 ----------
def _write_json(path: str, data: Dict[str, Any]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _read_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def parse_hp(items: List[Dict[str, Any]]) -> Optional[Tuple[int, int]]:
    """HP 文字在血條右側，例如 89899/102885。"""
    for it in items:
        t = it["text"].replace(" ", "")
        if 0.69 <= it["y"] <= 0.73 and "/" in t:
            a, _, b = t.partition("/")
            a, b = "".join(c for c in a if c.isdigit()), "".join(c for c in b if c.isdigit())
            if a and b and int(b) > 0:
                return int(a), int(b)
    return None


def parse_battle(items: List[Dict[str, Any]]) -> Optional[int]:
    """BATTLE 字樣正下方的數字＝第幾面。"""
    lab = next((it for it in items if it["text"].strip().upper() == "BATTLE"), None)
    if not lab:
        return None
    for it in items:
        t = it["text"].strip()
        if t.isdigit() and abs(it["x"] - lab["x"]) < 0.04 and 0 < it["y"] - lab["y"] < 0.03:
            return int(t)
    return None


def board_numbers(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """盤面內的數字（倒數、光子需求等），先原樣記錄，之後再學怎麼分類。"""
    out = []
    for it in items:
        t = it["text"].strip()
        if 0.18 <= it["y"] <= 0.66 and t.isdigit() and len(t) <= 2:
            out.append({"n": int(t), "x": round(it["x"], 3), "y": round(it["y"], 3)})
    return out


# ---------- 提案 ----------
def detect_photons_img(im) -> List[Tuple[int, int]]:
    """把畫面縮到 552x1200 後用 plan_now 的偵測（已知會誤認數字圈和弱點）。"""
    import tempfile
    from plan_now import detect_photons
    im2 = im.convert("RGB").resize((W, H))
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        im2.save(f.name)
        try:
            return detect_photons(f.name)
        finally:
            os.unlink(f.name)


def propose(ball: Optional[Tuple[float, float]], photons: List[Tuple[int, int]],
            hp: Optional[Tuple[int, int]], slot: int, profile: Dict[str, Any]) -> Dict[str, Any]:
    """第 1 版提案：還沒辨識怪物，只找「一段路內吃最多光子」的角度，並明講沒把握。"""
    import photon_plan as P
    if ball is None:
        return {"deg": None, "ss": False, "target": None, "confident": False,
                "reason": "找不到這回合的球，請在畫面上先點球、再點方向"}
    sx, sy = ball[0] * W, ball[1] * H
    best = (-1, 0.0)
    for k in range(0, 360 * 2):
        deg = k / 2
        got, taken = 0, set()
        for x, y, nb in P.trace(sx, sy, deg, length=1400, step=4.0):
            for i, (px, py) in enumerate(photons):
                if i not in taken and math.hypot(x - px, y - py) < P.R + 8:
                    taken.add(i)
                    got += 1
        if got > best[0]:
            best = (got, deg)
    reasons = [f"只看光子：這個角度一段路內可吃 {best[0]} 顆（還不會辨識怪物與倒數）"]
    if hp and hp[0] / hp[1] < 0.5:
        reasons.append(f"HP 只剩 {hp[0]}/{hp[1]}，考慮送光子給天使回血")
    return {"deg": best[1], "ss": False, "target": None, "confident": False,
            "reason": "；".join(reasons) + "。無把握，請確認目標或改方向"}


def path_preview(ball, deg) -> List[List[float]]:
    import photon_plan as P
    if ball is None or deg is None:
        return []
    pts = P.trace(ball[0] * W, ball[1] * H, deg, length=1400, step=20.0)
    return [[round(x / W, 4), round(y / H, 4)] for x, y, _ in pts]


# ---------- 紀錄 ----------
class Recorder:
    def __init__(self, tag: str):
        self.dir = os.path.join(BASE, "tools", "fixtures", "reizetsu", "assist_" + time.strftime("%m%d_%H%M%S") + tag)
        os.makedirs(self.dir, exist_ok=True)
        self.log_path = os.path.join(self.dir, "shots.jsonl")

    def save_frame(self, im, name: str) -> Optional[str]:
        if im is None:
            return None
        p = os.path.join(self.dir, name + ".png")
        im.save(p)
        return os.path.relpath(p, BASE)

    def write(self, row: Dict[str, Any]) -> None:
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def build_turn(im, items, slot, turn, rec: Recorder, profile) -> Dict[str, Any]:
    from ms_pilot.core.physics import extract_playfield_balls
    from ms_pilot.core.ball_labels import detect_balls
    seen = detect_balls(im) if im is not None else {}
    pos = {b["slot"]: (b["x"], b["y"]) for b in extract_playfield_balls(items) if b.get("slot")}
    src = "none"
    if slot in seen:
        ball, src = (seen[slot]["x"], seen[slot]["y"]), "label"
    elif slot in pos:
        ball, src = pos[slot], "ocr"
    else:
        ball = None
    photons = detect_photons_img(im) if im is not None else []
    hp = parse_hp(items)
    prop = propose(ball, photons, hp, slot, profile)
    frame = rec.save_frame(im, f"t{turn:02d}_s{slot}")
    return {
        "turn": turn, "slot": slot, "battle": parse_battle(items), "hp": hp,
        "ball": [round(ball[0], 4), round(ball[1], 4)] if ball else None,
        "ball_source": src,
        "all_balls": {str(k): [v["x"], v["y"]] for k, v in seen.items()},
        "photons": [[round(x / W, 4), round(y / H, 4)] for x, y in photons],
        "numbers": board_numbers(items), "frame": frame,
        "proposal": prop, "path": path_preview(ball, prop["deg"]),
    }


# ---------- 出手 ----------
def fire(client, ball, deg: float, ss: bool, slot: int) -> None:
    from farm_373 import launch_drag, load_live_config
    cfg = load_live_config()
    if ss:
        client.tap(SS_X[slot - 1], SS_Y)
        time.sleep(0.4)
    ux, uy = math.cos(math.radians(deg)) / W, -math.sin(math.radians(deg)) / H
    n = math.hypot(ux * W, uy * H)
    x1, y1, x2, y2 = launch_drag(ux / n, uy / n, float(cfg.get("pull_length", 0.18)))
    client.drag(x1, y1, x2, y2, hold_ms=int(cfg.get("gauge_hold_ms", 30)),
                duration_ms=int(cfg.get("pull_duration_ms", 440)))


def wait_decision(turn: int, client=None, slot: Optional[int] = None,
                  allowed=("fire", "skip_manual", "stop")) -> Dict[str, Any]:
    """等指揮艙的決定；期間若發現回合自己往前走（使用者手打），回傳 manual。不會因逾時自動出手。"""
    from ms_pilot.core.vision import active_deck_slot
    last_check = time.time()
    while True:
        d = _read_json(DECISION_PATH)
        if d and d.get("turn") == turn and d.get("action") in allowed:
            os.remove(DECISION_PATH)
            return d
        if client is not None and slot is not None and time.time() - last_check > 3.0:
            last_check = time.time()
            im = client.get_screenshot_image()
            s = active_deck_slot(im) if im is not None else None
            if s is not None and s != slot:
                return {"action": "manual_detected", "now_slot": s}
        time.sleep(0.5)


# ---------- 主流程 ----------
def run_battle(client, rec: Recorder, profile) -> str:
    from farm_reizetsu import wait_for_reizetsu_turn, handle_defeat_retreat
    from ms_pilot.core.vision import active_deck_slot
    turn, revives = 0, 0
    state, slot, items, _, im = wait_for_reizetsu_turn(client, None, 0.0)
    while True:
        if state == "CLEAR":
            return "CLEAR"
        if state == "DEFEAT":
            turn += 1
            frame = rec.save_frame(im, f"t{turn:02d}_defeat")
            can_revive = revives < MAX_REVIVES and any(it["text"].strip() == "是" for it in items)
            _write_json(STATE_PATH, {"status": "ASK_REVIVE", "turn": turn, "revives": revives,
                                     "max_revives": MAX_REVIVES, "can_revive": can_revive, "frame": frame,
                                     "t": time.time()})
            log(f"全滅。已吃 {revives} 次奇蹟罐，等指揮艙決定")
            d = wait_decision(turn, allowed=("revive", "retreat", "stop"))
            rec.write({"turn": turn, "event": "defeat", "frame": frame, "decision": d, "revives": revives})
            if d["action"] == "revive" and can_revive:
                yes = next(it for it in items if it["text"].strip() == "是")
                client.tap(yes["x"], yes["y"])
                revives += 1
                time.sleep(3)
                state, slot, items, _, im = wait_for_reizetsu_turn(client, None, 0.0)
                continue
            if d["action"] == "retreat":
                handle_defeat_retreat(client, items)
            return "DEFEAT"
        if state in ("TIMEOUT", "STUCK"):
            log(f"等回合狀態 {state}，重新等待")
            state, slot, items, _, im = wait_for_reizetsu_turn(client, None, 0.0)
            continue

        turn += 1
        info = build_turn(im, items, slot, turn, rec, profile)
        info.update({"status": "WAIT_DECISION", "revives": revives, "tags": TAGS, "t": time.time()})
        _write_json(STATE_PATH, info)
        client.release_owner()
        log(f"T{turn} {slot}號位 B{info['battle']} HP{info['hp']} 提案 {info['proposal']['deg']}° 等決定")

        d = wait_decision(turn, client, slot)
        row = {k: info[k] for k in ("turn", "slot", "battle", "hp", "ball", "photons", "numbers", "frame", "proposal")}
        row["decision"] = d
        if d["action"] == "stop":
            rec.write(row)
            return "STOPPED"

        if d["action"] == "fire":
            # 出手前再看一次，確認還是同一隻在持球（避免照舊盤面亂打）
            im_now = client.get_screenshot_image()
            if im_now is None or active_deck_slot(im_now) != slot:
                row["decision"] = {"action": "aborted_stale", "orig": d}
                log("出手前發現回合已變，取消這發")
            else:
                ball = tuple(d["ball"]) if d.get("ball") else (tuple(info["ball"]) if info["ball"] else None)
                if ball is None or d.get("deg") is None:
                    row["decision"] = {"action": "aborted_no_ball", "orig": d}
                else:
                    _write_json(STATE_PATH, {**info, "status": "FIRING"})
                    fire(client, ball, float(d["deg"]), bool(d.get("ss")), slot)
                    client.release_owner()
                    log(f"出手 {d['deg']}° SS={d.get('ss')} 標籤={d.get('tag')}")
        # 不論出手或手打，都等下一回合並記錄結果
        _write_json(STATE_PATH, {**info, "status": "WAITING_RESULT"})
        t_fire = time.time()
        state, slot, items, _, im = wait_for_reizetsu_turn(client, info["slot"], t_fire, max_wait_s=90)
        row["result"] = {"state": state, "hp_after": parse_hp(items) if items else None,
                         "battle_after": parse_battle(items) if items else None,
                         "next_frame": rec.save_frame(im, f"t{turn:02d}_after")}
        rec.write(row)


def dry_run(paths: List[str]) -> None:
    from PIL import Image
    rec = Recorder("_dry")
    profile = _read_json(STAGE_PROFILE) or {}
    for i, p in enumerate(paths, 1):
        im = Image.open(p)
        jp = os.path.splitext(p)[0] + ".json"
        items = _read_json(jp) if os.path.isfile(jp) else []
        if isinstance(items, dict):
            items = items.get("items", [])
        info = build_turn(im, items or [], 1, i, rec, profile)
        rec.write({**{k: info[k] for k in ("turn", "battle", "hp", "ball", "frame", "proposal")},
                   "src": p, "n_photons": len(info["photons"]), "numbers": info["numbers"]})
        print(os.path.basename(p), "B", info["battle"], "HP", info["hp"], "球", info["ball"],
              "光子", len(info["photons"]), "提案", info["proposal"]["deg"])
    _write_json(STATE_PATH, {**info, "status": "DRY_RUN", "t": time.time()})
    print("紀錄：", rec.log_path)


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] == "--dry-run":
        dry_run(args[1:])
        return
    import signal
    # 指揮艙的「結束代打」會送 SIGTERM：轉成正常結束，下面的 finally 才會釋放手機
    def bye(*_: Any) -> None:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)      # 只收第一次：釋放手機到一半再收到一次，不可以中斷釋放
        sys.exit(0)
    signal.signal(signal.SIGTERM, bye)
    try:                                                   # 裝置鎖：主手機同時只給一支腳本用（2026-11-23）
        from bond_devices import devlock
        devlock().hold_device("main16pm", "代打")
    except Exception as e:
        if type(e).__name__ == "Busy":
            print(f"{e}，這次不啟動")
            return
    from ms_pilot.core.client import iPhoneClient
    client = iPhoneClient()
    rec = Recorder("")
    profile = _read_json(STAGE_PROFILE) or {}
    try:
        if "--in-battle" not in args:
            from farm_reizetsu import navigate_to_reizetsu_battle
            _write_json(STATE_PATH, {"status": "NAVIGATING", "t": time.time()})
            if not navigate_to_reizetsu_battle(client):
                _write_json(STATE_PATH, {"status": "NAV_FAILED", "t": time.time()})
                log("導航失敗，停止")
                return
        result = run_battle(client, rec, profile)
        log(f"結束：{result}")
        if result == "CLEAR":
            from farm_373 import run_settlement
            run_settlement(client)
        _write_json(STATE_PATH, {"status": "DONE", "result": result, "log": os.path.relpath(rec.log_path, BASE),
                                 "t": time.time()})
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)      # 自己打完、正在釋放時才按停止：也不可以中斷釋放
        client.release_owner()


if __name__ == "__main__":
    main()
