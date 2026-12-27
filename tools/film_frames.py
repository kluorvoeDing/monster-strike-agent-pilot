"""
讀手機錄影（格式見 msctl/src/grab.c），和整理錄影的時間。

每張的時間是手機上真正拍下的時間。錄影卡住時，影格編號還是連續的，只有時間會跳一大段（2026-12-01 審查），
所以分析工具的空檔、停留、開頭、結尾全部看時間（秒），不看影格編號；每秒 30 張和 60 張都能用。
"""
import numpy as np

FR = 1 / 30               # 門檻都是照每秒 30 張訂的：n 張＝n * FR 秒
EPS = 0.008               # 拍照時間的抖動


def load(p):
    """(每張的時間, 取第幾張, 有幾張)。空檔、檔頭壞掉：0 張，不會丟例外。"""
    b=open(p,'rb').read()
    if len(b) < 12 or not 0 < int.from_bytes(b[4:8], "little") <= 4096 or not 0 < int.from_bytes(b[8:12], "little") <= 4096:
        return np.zeros(0), None, 0
    w,h=np.frombuffer(b[4:12],'<u4'); n=8+int(w)*int(h)*2; k=(len(b)-12)//n
    ts=np.array([np.frombuffer(b[12+i*n:20+i*n],'<f8')[0] for i in range(k)])
    def fr(i):
        a=np.frombuffer(b[20+i*n:12+(i+1)*n],'<u2').reshape(h,w)
        return np.stack([(a>>11)<<3,((a>>5)&63)<<2,(a&31)<<3],-1).astype('u1')
    return ts,fr,k


def why(raw):
    """錄影程式留下的訊息（背景錄影後來失敗的原因）。"""
    try:
        with open(raw[:-4] + ".log", encoding="utf-8", errors="replace") as f:
            return " ".join(f.read().split())[-160:] or "沒有訊息"
    except OSError:
        return "沒有訊息檔"


def quality(ts):
    """一段錄影的時間品質。bad 不是空的就不能用來分析。"""
    ts = np.asarray(ts, float)
    d = np.diff(ts)
    if len(ts) < 30:
        return {"n": len(ts), "bad": "不到 30 張"}
    q = {"n": len(ts), "secs": round(float(ts[-1] - ts[0]), 3), "fps": round(float((len(ts) - 1) / max(ts[-1] - ts[0], 1e-9)), 1),
         "mid": round(float(np.median(d)) * 1000, 1), "p99": round(float(np.percentile(d, 99)) * 1000, 1), "max": round(float(d.max()) * 1000, 1),
         "stall": int((d > 2.5 * FR).sum()), "bad": ""}
    if (d <= 0).any():
        q["bad"] = "時間往回跳或重複"
    elif d.max() > 1.0:
        q["bad"] = f"中間斷了 {d.max():.1f} 秒"
    return q


def read(fn):
    """讀 track.json。球號位置修正之前追的不能和新位置混用：標成不能分析，要重跑 track_film。
    呼叫的工具都用 iPhone 7／8 的盤面（高 1334）換算；別種畫面比例（iPhone XS）的路線也標成不能分析，免得拿錯座標去比。"""
    import json
    import shot_log
    with open(fn, encoding="utf-8") as f:
        track = json.load(f)
    if track.get("lab") != shot_log.LAB:
        track["quality"] = dict(track.get("quality") or {}, bad="球號位置修正之前追的，要重跑 track_film")
    size = track.get("size") or [750, 1334]
    if size[1] != 1334 and not (track.get("quality") or {}).get("bad"):
        track["quality"] = dict(track.get("quality") or {}, bad=f"畫面高 {size[1]}（不是 iPhone 7／8），這支工具還不會換算")
    return track


def start(track):
    """track.json → 錄影第一張的時間（和 pts 的時間同樣從出手紀錄算起）。舊檔沒有存，用每秒 30 張推。"""
    return track["ts0"] if "ts0" in track else track["pts"][0][1] - track["pts"][0][0] * FR if track["pts"] else 0.0


def between(track, lo, hi):
    """錄影開始後 lo～hi（照每秒 30 張算的張數）之間的點。"""
    t0 = start(track)
    return [p for p in track["pts"] if lo * FR + EPS < p[1] - t0 <= hi * FR + EPS]


def far(a, b, n):
    """a、b 兩點的時間差有沒有超過 n 張（每秒 30 張）。"""
    return b[1] - a[1] > n * FR + EPS
