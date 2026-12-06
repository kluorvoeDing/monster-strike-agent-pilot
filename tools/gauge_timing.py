"""
Measure Monster Strike gauge-shot timing from a screen recording.

While a ball is held, the enemy HP bar at the top (y ~ 0.156) turns into the gauge:
an empty black track that fills left->right, stays full briefly, then resets.
On release the bar freezes, so the frozen fill tells whether the gauge shot succeeded.

Usage: python3 tools/gauge_timing.py <recording.mp4>
Prints each gauge cycle (start, time to full, full window, period) and the frozen
state at release.
"""
import os
import subprocess
import sys
import tempfile

from PIL import Image

BAR_Y = 0.156
BAR_X = (0.045, 0.87)


def frames_with_times(video: str):
    out_dir = tempfile.mkdtemp(prefix="gauge_")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", video, "-fps_mode", "passthrough",
                    os.path.join(out_dir, "f_%05d.png")], check=True)
    info = subprocess.run(["ffmpeg", "-i", video, "-vf", "showinfo", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    times = [float(tok.split(":")[1]) for tok in info.split() if tok.startswith("pts_time:")]
    files = sorted(f for f in os.listdir(out_dir) if f.endswith(".png"))
    return [(t, os.path.join(out_dir, f)) for t, f in zip(times, files)]


def empty_share(path: str) -> float:
    """Share of the gauge track that is still empty (black). 1.0 = empty, 0.0 = full."""
    im = Image.open(path).convert("RGB")
    w, h = im.size
    px = im.load()
    y = int(BAR_Y * h)
    xs = range(int(BAR_X[0] * w), int(BAR_X[1] * w))
    return sum(1 for x in xs if sum(px[x, y]) < 20) / len(xs)


def main(video: str) -> None:
    series = [(t, empty_share(p)) for t, p in frames_with_times(video)]
    visible = [(t, e) for t, e in series if e > 0.005 or True]
    # A cycle starts when the track jumps back to (almost) fully empty.
    starts = [t for (t0, e0), (t, e) in zip(visible, visible[1:]) if e > 0.9 and e0 < 0.5]
    first = next((t for t, e in visible if e > 0.9), None)
    if first is not None and (not starts or starts[0] - first > 0.1):
        starts.insert(0, first)
    print(f"{len(series)} frames, gauge cycles start at: {[round(s, 2) for s in starts]}")
    for a, b in zip(starts, starts[1:] + [None]):
        seg = [(t, e) for t, e in series if t >= a and (b is None or t < b)]
        full = [t for t, e in seg if e < 0.05]
        if full:
            print(f"  cycle @{a:.2f}s: full from +{full[0]-a:.2f}s to +{full[-1]-a:.2f}s"
                  + (f", period {b-a:.2f}s" if b else ""))
    # Frozen state: the last stretch where the value stops changing.
    tail = [e for t, e in series if t > (starts[-1] if starts else 0)]
    if tail:
        last = tail[-1]
        verdict = "FULL (gauge success)" if last < 0.05 else f"{(1-last)*100:.0f}% filled (gauge FAILED)"
        print(f"frozen at release: {verdict}")


if __name__ == "__main__":
    main(sys.argv[1])
