"""
錄畫面用（四台都可以：iPhone 8／7 越獄機、主手機 main16pm、ipad）：點一下（或不點）再存結果畫面，給離線重播用。
tools/tap_and_capture.py 只能用 iphone-use（主手機）；這支走 bond_devices.Device（遊戲座標、Mac Vision 文字辨識）。

  python3 tools/jb_capture.py <裝置> <資料夾> <名稱> [等待秒數]                    只存目前畫面
  python3 tools/jb_capture.py <裝置> <資料夾> <名稱> tap <gx> <gy> "<原因>" [等待秒數]
  python3 tools/jb_capture.py <裝置> <資料夾> <名稱> drag <x1> <y1> <x2> <y2> <ms> "<原因>" [等待秒數]

座標一律是遊戲座標（0~1）。存成 tools/fixtures/<資料夾>/<名稱>.png 與 <名稱>.json（遊戲座標的文字）。
每次點擊寫進 tools/fixtures/<資料夾>/taps.log。會拿這台的裝置鎖（別的腳本在用就不動）。

  python3 tools/jb_capture.py hold <裝置> <帳號路徑> [切換]   佔位：一直拿著裝置鎖＋帳號鎖（錄畫面期間別的腳本不會來換帳號），
                                                       加「切換」會先把這個帳號換進遊戲；停止：Ctrl+C 或 kill
"""
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bond_devices as D  # noqa: E402


def hold(dev_name: str, path: str, do_switch: bool) -> None:
    dl = D.devlock()
    dl.hold_device(dev_name, "錄畫面")
    if not dl.lock_account(path, "錄畫面", dev_name):
        raise SystemExit(f"{path} 正在被{(dl.account_owner(path) or {}).get('task')}使用")
    if do_switch:
        dev = D.JailbreakDevice(dev_name, print)
        try:
            dev.m.switch(path, save_current=False)
        except Exception as e:
            if getattr(e, "untouched", False):      # msctl.PhoneSaveChanged：手機上有還沒存回的變動，沒有覆蓋
                raise SystemExit(f"沒有換帳號：{e}。{e.hint}") from None
            raise
    print(f"佔位中：{dev_name}、{path}", flush=True)
    while True:
        time.sleep(5)


def main() -> None:
    a = sys.argv[1:]
    if a[0] == "hold":
        return hold(a[1], a[2], len(a) > 3 and a[3] == "切換")
    dev_name, folder, name = a[0], a[1], a[2]
    rest = a[3:]
    out = os.path.join(ROOT, "tools", "fixtures", folder)
    os.makedirs(out, exist_ok=True)
    taps = os.path.join(out, "taps.log")

    def log(msg: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line)
        with open(taps, "a", encoding="utf-8") as f:
            f.write(line + f" -> {name}\n")

    dl = D.devlock()
    owner = dl.device_owner(dev_name)
    mine = False
    if owner and owner.get("task") == "錄畫面":
        pass                       # 錄畫面的「佔位程式」（hold）拿著鎖：同一件工作，可以用
    elif owner:
        raise SystemExit(f"{dev_name} 正在被{owner.get('task')}使用，不動")
    else:
        dl.hold_device(dev_name, "錄畫面")
        mine = True
    # 2026-11-29：主手機／iPad 也能錄（iphone-use；每次呼叫結束就釋放手機）
    dev = D.JailbreakDevice(dev_name, log) if dev_name in ("iphone8", "iphone7") else \
        D.IphoneUseDevice(dev_name, "default" if dev_name == "main16pm" else "ipad", log)
    try:
        wait = 1.5
        if rest and rest[0] == "tap":
            gx, gy, why = float(rest[1]), float(rest[2]), rest[3]
            wait = float(rest[4]) if len(rest) > 4 else wait
            dev.tap(gx, gy, why)
            time.sleep(wait)
        elif rest and rest[0] == "drag":
            x1, y1, x2, y2, ms, why = float(rest[1]), float(rest[2]), float(rest[3]), float(rest[4]), int(rest[5]), rest[6]
            wait = float(rest[7]) if len(rest) > 7 else wait
            dev.drag((x1, y1), (x2, y2), ms, why)
            time.sleep(wait)
        elif rest:
            time.sleep(float(rest[0]))
        items = dev.look()
        shutil.copy(dev.last_png, os.path.join(out, f"{name}.png"))
        with open(os.path.join(out, f"{name}.json"), "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False)
        try:
            import event_screens
            print(f"  [看一張 {dev.last_look_s:.1f} 秒；活動冒險分類：{event_screens.classify(items)}]")
            sid = os.environ.get("STAGE")       # STAGE=roa：順便印出活動冒險腳本在這張畫面會做什麼（只印、不執行）
            if sid:
                mem = {"tried": [], "acc": {"target": event_screens.STAGES[sid]}}
                sc = event_screens.classify(items)
                act = event_screens.step(sc, items, mem)
                if act.get("kind") == "wait":
                    act = event_screens.step(sc, items, mem)
                print(f"  [腳本會做：{ {k: (round(v, 3) if isinstance(v, float) else v) for k, v in act.items()} }]")
        except Exception as e:
            print(f"  [分類失敗：{e}]")
        for i in sorted(items, key=lambda i: (round(i["y"], 2), i["x"])):
            print(f"  ({i['x']:.3f}, {i['y']:.3f}) {i['text']}")
    finally:
        if mine:
            dl.release_device(dev_name)
        dev.close()


if __name__ == "__main__":
    main()
