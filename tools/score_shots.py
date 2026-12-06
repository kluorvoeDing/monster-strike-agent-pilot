"""
Score path predictions against where each ball actually came to rest.

Reads .debug_captures/shots/shots.jsonl (one line per fired shot, written by farm_fight.py)
and reports, per shot, how far the resting ball is from the predicted centre line.
A 貫通 ball should rest on its line, give or take one ball radius.

Usage: python3 tools/score_shots.py [--resim] [--last N]
  --resim  recompute the path with the current physics model instead of the logged one,
           so a model change can be re-scored against old shots.
"""
import json
import math
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from ms_pilot.core.physics import BALL_R_PX, SCREEN_PX, simulate_path  # noqa: E402

W, H = SCREEN_PX


def dist_to_path(p, path):
    """Pixel distance from point p to polyline path, plus the bounce index of the nearest segment."""
    px, py = p[0] * W, p[1] * H
    best = (float("inf"), -1)
    for i, ((ax, ay), (bx, by)) in enumerate(zip(path, path[1:])):
        ax, ay, bx, by = ax * W, ay * H, bx * W, by * H
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
        d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        if d < best[0]:
            best = (d, i)
    return best


def main():
    resim = "--resim" in sys.argv
    last = int(sys.argv[sys.argv.index("--last") + 1]) if "--last" in sys.argv else None
    path = os.path.join(BASE, ".debug_captures", "shots", "shots.jsonl")
    # Rows without a rest position (ball label not read, or stuck shot) cannot be scored.
    shots = [s for s in (json.loads(l) for l in open(path, encoding="utf-8") if l.strip()) if s.get("rest")]
    if last:
        shots = shots[-last:]
    ok = 0
    errs = []
    for s in shots:
        fp = s["fired_path"]
        if resim:
            fp = [(x / W, y / H) for x, y in simulate_path(
                tuple(s["start"]), (s["vec"][0] * W, s["vec"][1] * H), max_len_px=9000.0, max_bounces=14)]
        d, seg = dist_to_path(s["rest"], fp)
        good = d <= BALL_R_PX
        ok += good
        errs.append(d)
        print(f"{s['ts']} r{s['run']} T{s['turn']:>2} S{s['slot']} {s.get('source','')[:5]:5} "
              f"vec=({s['vec'][0]:+.2f},{s['vec'][1]:+.2f}) rest=({s['rest'][0]:.2f},{s['rest'][1]:.2f}) "
              f"off={d:5.1f}px seg={seg:>2} {'OK' if good else 'MISS'}  {s.get('board') or ''}")
    if shots:
        errs.sort()
        print(f"\n{ok}/{len(shots)} on path (<= {BALL_R_PX:.0f}px)  median {errs[len(errs)//2]:.1f}px")


if __name__ == "__main__":
    main()
