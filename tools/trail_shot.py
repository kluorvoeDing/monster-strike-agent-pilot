"""
Trail image of a recorded shot: per-pixel max change versus the last frame before
launch, over the first `span` seconds after launch, with the predicted path on top.
The ball's real route shows up as a bright streak.

Usage: python3 tools/trail_shot.py <shot_index> [span_s=0.8] [path_json]
"""
import json, math, os, sys
import numpy as np
from PIL import Image, ImageDraw
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE); sys.path.insert(0, os.path.join(BASE, "tools"))
import track_shot as T

W, H = 552, 1200


def launch_time(times, frames, start):
    """First frame where the ball's own patch at the start changes a lot."""
    sx, sy = int(start[0] * W), int(start[1] * H)
    ref = None
    for i, (t, f) in enumerate(zip(times, frames)):
        patch = f[sy - 20:sy + 21, sx - 20:sx + 21]
        if ref is None:
            ref = patch
            continue
        if np.abs(patch - ref).mean() > 40 and t > 0.5:
            return i
    return None


def trail(shot, span=0.8, path=None):
    times, frames = T.read_frames(T.video_path(shot["video"]))
    i0 = launch_time(times, frames, shot["start"])
    bg = frames[max(0, i0 - 1)]
    acc = np.zeros((H, W), dtype=np.float32)
    for t, f in zip(times[i0:], frames[i0:]):
        if t - times[i0] > span:
            break
        acc = np.maximum(acc, np.abs(f - bg).mean(axis=2))
    im = Image.fromarray(bg.astype(np.uint8)).convert("RGB")
    base = np.asarray(im).astype(np.float32) * 0.35
    a = np.clip(acc / 120.0, 0, 1)[..., None]
    out = (base * (1 - a) + np.array([255, 255, 255]) * a).astype(np.uint8)
    im = Image.fromarray(out)
    dr = ImageDraw.Draw(im, "RGBA")
    pts = [(x * W, y * H) for x, y in (path or shot["fired_path"])]
    acc_len, short = 0.0, [pts[0]]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        L = math.hypot(bx - ax, by - ay)
        short.append((bx, by)); acc_len += L
        if acc_len > 1800: break
    for (ax, ay), (bx, by) in zip(short, short[1:]):
        dr.line((ax, ay, bx, by), fill=(0, 255, 0, 60), width=int(T.BALL_R_PX * 2))
        dr.line((ax, ay, bx, by), fill=(0, 255, 0, 255), width=2)
    for x, y, r in shot.get("blocks", []):
        dr.rectangle(((x - r) * W, y * H - r * W, (x + r) * W, y * H + r * W), outline=(255, 220, 0, 255), width=2)
    for x, y, r in shot.get("holes", []):
        dr.ellipse(((x - r) * W, y * H - r * W, (x + r) * W, y * H + r * W), outline=(255, 0, 255, 255), width=2)
    return im.crop((0, int(0.15 * H), W, int(0.72 * H))), times[i0]


if __name__ == "__main__":
    shots = [json.loads(l) for l in open(os.path.join(T.SHOTS, "shots.jsonl"), encoding="utf-8") if l.strip()]
    k = int(sys.argv[1]); span = float(sys.argv[2]) if len(sys.argv) > 2 else 0.8
    im, t0 = trail(shots[k], span)
    out = os.path.join(T.SHOTS, f"trail_{k}.png"); im.save(out); print(out, "launch at", round(t0, 2))
