"""
Track the launched ball in a recorded shot and compare it with the predicted path.

Each recorded shot in .debug_captures/shots/shots.jsonl has "video", "start", "vec",
"fired_path". The ball is tracked by template matching: the template is the ball at
rest at "start" in the first frame; each later frame is searched around a
constant-velocity prediction.

Usage: python3 tools/track_shot.py [shot_index ...] [--old]   (default: every shot with a video)

RELIABLE: launch angle only. The path after the first contact cannot be followed at the
phone's ~28 fps recording rate (see track_on_path). Judge bounce accuracy with target
hit/miss data instead (tools/score_shots.py stop-point check is near chance: 63% real vs
55% shuffled on 169 shots, 2026-10-26).
Writes .debug_captures/shots/track_<ts>.png (board + predicted band + tracked points)
and prints launch-angle error, bounce points and how long the ball stays on the line.
"""
import json
import math
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from ms_pilot.core.physics import BALL_R_PX  # noqa: E402

W, H = 552, 1200
SHOTS = os.path.join(BASE, ".debug_captures", "shots")
TPL = 18  # half size of the template patch (inner part of the ball)


def read_frames(video):
    times = []
    info = subprocess.run(["ffmpeg", "-i", video, "-vf", "showinfo", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    times = [float(t.split(":")[1]) for t in info.split() if t.startswith("pts_time:")]
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", video, "-fps_mode", "passthrough",
                          "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True).stdout
    n = len(raw) // (W * H * 3)
    frames = np.frombuffer(raw[: n * W * H * 3], dtype=np.uint8).reshape(n, H, W, 3).astype(np.float32)
    return times[:n], frames


def match(frame, tpl, cx, cy, rad):
    """Best SSD match of tpl centred within rad px of (cx, cy). Returns (x, y, score)."""
    x0, x1 = max(TPL, int(cx - rad)), min(W - TPL - 1, int(cx + rad))
    y0, y1 = max(TPL, int(cy - rad)), min(H - TPL - 1, int(cy + rad))
    if x1 <= x0 or y1 <= y0:
        return cx, cy, float("inf")
    region = frame[y0 - TPL:y1 + TPL + 1, x0 - TPL:x1 + TPL + 1]
    win = np.lib.stride_tricks.sliding_window_view(region, (2 * TPL + 1, 2 * TPL + 1, 3))[:, :, 0]
    ssd = ((win - tpl) ** 2).mean(axis=(2, 3, 4))
    iy, ix = np.unravel_index(np.argmin(ssd), ssd.shape)
    return x0 + ix, y0 + iy, float(ssd[iy, ix])


def _blur(a, k=5):
    c = np.cumsum(np.cumsum(np.pad(a, ((k, k), (k, k), (0, 0)), mode="edge"), 0), 1)
    c = np.pad(c, ((1, 0), (1, 0), (0, 0)))
    return (c[2 * k:, 2 * k:] - c[:-2 * k, 2 * k:] - c[2 * k:, :-2 * k] + c[:-2 * k, :-2 * k]) / (2 * k) ** 2


R = 22          # template half size (inner ball)
NCC_MIN = 0.80  # confident detections only; teammates' balls score ~0.6


def _ncc_best(f, tz, tn, x0, x1, y0, y1, step):
    reg = f[y0 - R:y1 + R + 1, x0 - R:x1 + R + 1]
    win = np.lib.stride_tricks.sliding_window_view(reg, (2 * R + 1, 2 * R + 1, 3))[::step, ::step, 0]
    wz = win - win.mean(axis=(2, 3, 4), keepdims=True)
    ncc = (wz * tz).sum(axis=(2, 3, 4)) / (np.sqrt((wz ** 2).sum(axis=(2, 3, 4))) * tn + 1e-6)
    iy, ix = np.unravel_index(np.argmax(ncc), ncc.shape)
    return x0 + ix * step, y0 + iy * step, float(ncc[iy, ix])


def track(times, frames, start, max_s=9.0):
    """
    Global search per frame (the ball moves up to ~140 px/frame at 28 fps, too fast to
    follow locally). Motion blur is reduced by blurring frame and template; only NCC >=
    NCC_MIN counts, and only where the frame differs from the last pre-launch frame
    (rejects static look-alikes). Returns [(t, x, y, ncc)], first entry = rest position.
    """
    sx, sy = int(start[0] * W), int(start[1] * H)
    f0 = _blur(frames[0])
    tpl = f0[sy - R:sy + R + 1, sx - R:sx + R + 1]
    tz = tpl - tpl.mean()
    tn = float(np.sqrt((tz ** 2).sum()))
    X0, X1, Y0, Y1 = R + 1, W - R - 2, int(0.15 * H), int(0.71 * H)
    out = [(times[0], float(sx), float(sy), 1.0)]
    released = None
    bg = f0
    for t, fr in zip(times[1:], frames[1:]):
        if released is not None and t - released > max_s:
            break
        f = _blur(fr)
        if released is None:
            # Ball still at the start? keep refreshing the background until it leaves.
            x, y, sc = _ncc_best(f, tz, tn, max(X0, sx - 15), min(X1, sx + 15), max(Y0, sy - 15), min(Y1, sy + 15), 1)
            if sc >= NCC_MIN:
                bg = f
                continue
        diff = np.abs(f - bg).mean(axis=2)
        x, y, sc = _ncc_best(f, tz, tn, X0, X1, Y0, Y1, 3)
        x, y, sc = _ncc_best(f, tz, tn, max(X0, x - 3), min(X1, x + 3), max(Y0, y - 3), min(Y1, y + 3), 1)
        if sc < NCC_MIN:
            continue
        if diff[y - 12:y + 13, x - 12:x + 13].mean() < 18 and math.hypot(x - sx, y - sy) > 30:
            continue  # same as before launch: a static look-alike, not the ball
        if released is None:
            released = t
        out.append((t, float(x), float(y), sc))
    return out


# ---------------------------------------------------------------------------
# Linked tracker (default). The old global matcher locked onto look-alikes: other
# balls, the character row and full-screen effect text. This one follows ONE ball
# from its launch, frame by frame:
#   * NCC maps via FFT on half-resolution frames (fast), two templates: the ball at
#     rest and the last confident patch (the moving ball glows and looks different);
#   * several peaks per frame, never just the best one;
#   * first detection must lie in a cone around the launch direction;
#   * later detections must sit near a constant-velocity prediction reflected off the
#     board walls; a bigger jump in another direction is accepted only with a strong
#     score (block bounce);
#   * three missed frames in a row end the track: a short honest track beats a long
#     wrong one.
# ---------------------------------------------------------------------------
from scipy.ndimage import uniform_filter  # noqa: E402
from scipy.signal import fftconvolve  # noqa: E402

from ms_pilot.core.physics import BOARD_BOUNDS  # noqa: E402

S = 0.5                     # processing scale
RS = 11                     # template half size at processing scale (ball r ~14 px)
PEAK_MIN = 0.50
CONE_DEG = 30.0
MAX_MISSES = 3


def _ncc_map(f, tpl):
    """Normalized cross-correlation of tpl over f (both HxWx3), 'valid' positions centred."""
    th, tw = tpl.shape[:2]
    n = th * tw * 3
    tz = tpl - tpl.mean()
    tn = math.sqrt(float((tz ** 2).sum())) + 1e-6
    num = sum(fftconvolve(f[:, :, c], tz[::-1, ::-1, c], mode="same") for c in range(3))
    m = uniform_filter(f, size=(th, tw, 1)).sum(axis=2) / 3.0
    sq = uniform_filter(f ** 2, size=(th, tw, 1)).sum(axis=2) * (th * tw)
    var = np.maximum(sq - n * m ** 2, 1e-6)
    return num / (np.sqrt(var) * tn)


def _peaks(ncc, k=8, sup=7, y0=0, y1=None):
    a = ncc.copy()
    a[:y0] = -1
    if y1 is not None:
        a[y1:] = -1
    a[:, :RS] = -1
    a[:, -RS:] = -1
    out = []
    for _ in range(k):
        iy, ix = np.unravel_index(np.argmax(a), a.shape)
        sc = float(a[iy, ix])
        if sc < PEAK_MIN:
            break
        out.append((ix, iy, sc))
        a[max(0, iy - sup):iy + sup + 1, max(0, ix - sup):ix + sup + 1] = -1
    return out


def _reflect(x, y, lo_x, hi_x, lo_y, hi_y):
    vxs = vys = 1
    for _ in range(4):
        if x < lo_x:
            x, vxs = 2 * lo_x - x, -vxs
        elif x > hi_x:
            x, vxs = 2 * hi_x - x, -vxs
        if y < lo_y:
            y, vys = 2 * lo_y - y, -vys
        elif y > hi_y:
            y, vys = 2 * hi_y - y, -vys
    return x, y, vxs, vys


def _densify(path, step=4.0):
    """Points every `step` px along the polyline: [(x, y, s, seg_idx)]."""
    pts, acc = [], 0.0
    for k, ((ax, ay), (bx, by)) in enumerate(zip(path, path[1:])):
        L = math.hypot(bx - ax, by - ay)
        n = max(1, int(L // step))
        for j in range(n):
            f = j / n
            pts.append((ax + f * (bx - ax), ay + f * (by - ay), acc + f * L, k))
        acc += L
    pts.append((path[-1][0], path[-1][1], acc, len(path) - 2))
    return np.array(pts)


ON_PATH_PX = 22.0       # a sighting counts as "on the predicted path" within this many px
VMAX = 14000.0          # px/s, faster than any launch seen
LOST_FRAMES = 4
STALL_PX = 8.0          # hit-stop: the game freezes the ball for a few frames on contact
DIFF_FULL = 70.0        # mean |frame - background| that counts as a full-strength blob


def track_on_path(times, frames, start, vec, path, max_s=9.0):
    """
    Follow the ball ALONG THE PREDICTED PATH. The ball moves ~250-300 px per frame, so it
    usually bounces between two frames and cannot be chained freely. Instead, every
    frame's moving candidates are matched to the path, and the ball must advance along
    it (arc length increasing at a plausible speed). When it is not seen on the path for
    LOST_FRAMES frames, reality has left the prediction there.
    Returns (track, lost_info, stray): track = [(t, x, y, score, s)], first = rest;
    stray = moving candidates seen right after the loss (where the ball really went).
    """
    hh, ww = int(H * S), int(W * S)
    fr = [np.asarray(Image.fromarray(f.astype(np.uint8)).resize((ww, hh), Image.BILINEAR), dtype=np.float32)
          for f in frames]
    sx, sy = start[0] * W * S, start[1] * H * S
    ix0, iy0 = int(round(sx)), int(round(sy))
    tpl_rest = fr[0][iy0 - RS:iy0 + RS + 1, ix0 - RS:ix0 + RS + 1]
    y0, y1 = int(BOARD_BOUNDS[2] * H * S) - 4, int(BOARD_BOUNDS[3] * H * S) + 4
    dense = _densify(path)
    track = [(times[0], sx / S, sy / S, 1.0, 0.0)]
    rel = None
    for i in range(1, len(fr)):
        a = _ncc_map(fr[i][iy0 - 2 * RS:iy0 + 2 * RS + 1, ix0 - 2 * RS:ix0 + 2 * RS + 1], tpl_rest)
        if float(a[RS:-RS, RS:-RS].max()) < 0.80:
            rel = i
            break
    if rel is None:
        return track, {"reason": "no launch seen"}, []
    bg = fr[rel - 1]
    t_rel = times[rel - 1]
    tpl_live = None
    s_prev, t_prev, lost = 0.0, t_rel, 0
    speeds = []
    stray = []
    lost_info = None
    for i in range(rel, len(fr)):
        t = times[i]
        if t - t_rel > max_s:
            break
        ncc = _ncc_map(fr[i], tpl_rest)
        if tpl_live is not None:
            ncc = np.maximum(ncc, _ncc_map(fr[i], tpl_live))
        diff = np.abs(fr[i] - bg).mean(axis=2)
        moving = []
        for cx, cy, sc in _peaks(ncc, k=12, y0=y0, y1=y1):
            if diff[max(0, cy - 6):cy + 7, max(0, cx - 6):cx + 7].mean() >= 12:
                moving.append((cx / S, cy / S, sc))
        # The moving ball is drawn as a small glowing sphere, not the portrait it shows at
        # rest, so also take ball-sized blobs of change as candidates (score capped at 0.6).
        dbox = uniform_filter(diff, size=2 * RS + 1)
        dbox[max(0, iy0 - 2 * RS):iy0 + 2 * RS + 1, max(0, ix0 - 2 * RS):ix0 + 2 * RS + 1] *= 0.3  # hole it left
        for cx, cy, sc in _peaks(np.minimum(dbox / DIFF_FULL, 1.0), k=8, y0=y0, y1=y1):
            moving.append((cx / S, cy / S, 0.6 * sc))
        if lost_info is not None:
            stray.extend((t, x, y, sc) for x, y, sc in moving)
            if len(stray) >= 12 or t - lost_info["t"] > 0.4:
                break
            continue
        dt = t - t_prev
        # Speed continuity: once the along-path speed is known, the advance this frame must
        # be close to it. A stall (hit-stop on contact) is always allowed.
        v_est = float(np.median(speeds[-3:])) if speeds else None
        if v_est is None:
            lo_ds, hi_ds, want = -STALL_PX, VMAX * dt + 30, None
        else:
            lo_ds, hi_ds, want = -STALL_PX, 1.5 * v_est * dt + 30, v_est * dt
        best = None
        for x, y, sc in moving:
            d = np.hypot(dense[:, 0] - x, dense[:, 1] - y)
            ds_all = dense[:, 2] - s_prev
            ok = (ds_all >= lo_ds) & (ds_all <= hi_ds) & (d <= ON_PATH_PX)
            if not ok.any():
                continue
            j = int(np.argmin(np.where(ok, d, np.inf)))
            ds = float(ds_all[j])
            if want is None:
                cost = -ds / 50 - sc          # first sightings: furthest along, strongest
            else:
                stall = abs(ds) <= STALL_PX
                cost = min(abs(ds - want), abs(ds) + 25 if stall else 1e9) / max(want, 20) - 0.5 * sc
            if best is None or cost < best[5]:
                best = (x, y, sc, float(dense[j, 2]), float(d[j]), cost)
        if best is None:
            lost += 1
            if lost >= LOST_FRAMES and len(track) > 1:
                j = int(np.argmin(np.abs(dense[:, 2] - s_prev)))
                seg = int(dense[j, 3])
                nxt = path[min(seg + 1, len(path) - 1)]
                lost_info = {"t": t, "s": round(s_prev), "seg": seg,
                             "to_next_bounce_px": round(math.hypot(nxt[0] - track[-1][1], nxt[1] - track[-1][2]))}
            elif len(track) == 1 and t - t_rel > 0.5:
                lost_info = {"t": t, "s": 0, "seg": 0, "reason": "never seen on path"}
            continue
        x, y, sc, s_now, _, _ = best
        s_now = max(s_now, s_prev)
        if s_now - s_prev > STALL_PX and dt > 0:
            speeds.append((s_now - s_prev) / dt)
        track.append((t, x, y, round(sc, 3), round(s_now)))
        s_prev, t_prev, lost = s_now, t, 0
        if sc >= 0.65 or tpl_live is None:
            ix, iy = int(x * S), int(y * S)
            patch = fr[i][iy - RS:iy + RS + 1, ix - RS:ix + RS + 1]
            if patch.shape == tpl_rest.shape:
                tpl_live = patch
    if lost_info is None:
        lost_info = {"reason": "followed to the end of the video / ball stopped", "s": round(s_prev)}
    return track, lost_info, stray


def follow_path(dets, path, max_jump=600.0):
    """
    Walk detections in time order along the predicted polyline, forward only.
    Returns (on_path_len_px, first_off_detection or None, offsets).
    """
    segs = []
    acc = 0.0
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        L = math.hypot(bx - ax, by - ay)
        segs.append((ax, ay, bx, by, acc, L))
        acc += L
    pos = 0.0
    offs = []
    for p in dets:
        best = (float("inf"), pos)
        for ax, ay, bx, by, s0, L in segs:
            if s0 + L < pos or s0 > pos + max_jump:
                continue
            dx, dy = bx - ax, by - ay
            t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[1] - ax) * dx + (p[2] - ay) * dy) / (L * L)))
            sl = s0 + t * L
            if sl < pos - 5:
                continue
            d = math.hypot(p[1] - ax - t * dx, p[2] - ay - t * dy)
            if d < best[0]:
                best = (d, sl)
        offs.append(round(best[0]))
        if best[0] > BALL_R_PX:
            return pos, p, offs
        pos = best[1]
    return pos, None, offs


def seg_dist(px, py, path):
    best = (float("inf"), -1)
    for i, ((ax, ay), (bx, by)) in enumerate(zip(path, path[1:])):
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        d = math.hypot(px - ax - t * dx, py - ay - t * dy)
        if d < best[0]:
            best = (d, i)
    return best


def video_path(v):
    import re
    m = re.search(r"(/\S+\.mp4)", v or "")
    return m.group(1) if m else None


def analyse(shot):
    times, frames = read_frames(video_path(shot["video"]))
    path = [(x * W, y * H) for x, y in shot["fired_path"]]
    stray, lost = [], None
    if OLD:
        pts = track(times, frames, shot["start"])
    else:
        pts, lost, stray = track_on_path(times, frames, shot["start"], shot["vec"], path)
    mv = pts[1:]
    out = {"frames": len(times), "seen_on_path": len(mv)}
    total = sum(math.hypot(bx - ax, by - ay) for (ax, ay), (bx, by) in zip(path, path[1:]))
    if mv:
        k = min(1, len(mv) - 1)   # the first two sightings are still on the first segment
        ax, ay = mv[k][1] - pts[0][1], mv[k][2] - pts[0][2]
        if math.hypot(ax, ay) > 40:
            actual = math.degrees(math.atan2(ay, ax))
            pred = math.degrees(math.atan2(shot["vec"][1] * H, shot["vec"][0] * W))
            out["angle_err_deg"] = round((actual - pred + 180) % 360 - 180, 2)
    if OLD:
        on_len, off_pt, offs = follow_path(mv, path)
        out["on_path_px"] = round(on_len)
        out["left_path_at"] = (round(off_pt[1]), round(off_pt[2]), round(off_pt[0], 2)) if off_pt else None
    else:
        # Only the launch angle (first sightings) is trustworthy. At ~28 fps the ball moves
        # 250-300 px per frame, the game freezes it ~1 s on contact under full-screen
        # effects, and the tracker then latches onto the trail: whole-path numbers are NOT
        # reliable on this stage (checked by eye on #72, 2026-10-26). Shown for debugging only.
        out["debug_unreliable"] = {"on_path_px": lost.get("s", 0), "path_px": round(total)}
    # overlay
    board = shot.get("board")
    im = Image.open(os.path.join(BASE, board)).convert("RGB") if board else Image.fromarray(frames[0].astype(np.uint8))
    im = im.resize((W, H))
    dr = ImageDraw.Draw(im, "RGBA")
    short, acc = [path[0]], 0.0
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        L = math.hypot(bx - ax, by - ay)
        if acc + L >= 2500:
            f = (2500 - acc) / L
            short.append((ax + f * (bx - ax), ay + f * (by - ay)))
            break
        short.append((bx, by)); acc += L
    for (ax, ay), (bx, by) in zip(short, short[1:]):
        dr.line((ax, ay, bx, by), fill=(0, 255, 0, 70), width=int(BALL_R_PX * 2))
        dr.line((ax, ay, bx, by), fill=(0, 255, 0, 255), width=2)
    for i, p in enumerate(pts):
        dr.ellipse((p[1] - 5, p[2] - 5, p[1] + 5, p[2] + 5), fill=(255, 40, 40, 255))
        dr.text((p[1] + 6, p[2] - 6), str(i), fill=(255, 255, 255, 255))
    for _, x, y, _ in stray:
        dr.ellipse((x - 5, y - 5, x + 5, y + 5), outline=(0, 200, 255, 255), width=2)
    name = os.path.join(SHOTS, f"track_{shot['ts'].replace(' ', '_').replace(':', '')}_t{shot['turn']}.png")
    im.crop((0, int(0.15 * H), W, int(0.72 * H))).save(name)
    out["overlay"] = name
    return out


OLD = "--old" in sys.argv


def main():
    shots = [json.loads(l) for l in open(os.path.join(SHOTS, "shots.jsonl"), encoding="utf-8") if l.strip()]
    idx = [int(a) for a in sys.argv[1:] if not a.startswith("--")] or [i for i, s in enumerate(shots) if s.get("video")]
    for i in idx:
        s = shots[i]
        if not video_path(s.get("video")) or not os.path.isfile(video_path(s["video"])):
            print(i, "no video")
            continue
        r = analyse(s)
        print(f"#{i} T{s['turn']} S{s['slot']} vec=({s['vec'][0]:+.2f},{s['vec'][1]:+.2f}) "
              + json.dumps({k: v for k, v in r.items() if k != "offsets_px"}, ensure_ascii=False))
        print("   offsets:", r.get("offsets_px"))


if __name__ == "__main__":
    main()
