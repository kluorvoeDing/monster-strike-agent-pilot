"""
One logged tap, then record the resulting screen (screenshot + OCR) for offline replay.
Usage: python3 tools/tap_and_capture.py <x> <y> "<why>" <name> [wait_s]
       (x = "-" to only capture)
Taps are appended to tools/fixtures/library/taps.log.
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ms_pilot.core.client import iPhoneClient  # noqa: E402

x, y, why, name = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
wait = float(sys.argv[5]) if len(sys.argv) > 5 else 1.5
if x != "-":
    with open(os.path.join(ROOT, "tools", "fixtures", "library", "taps.log"), "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} tap ({x}, {y}) {why} -> {name}\n")
    c = iPhoneClient(owner="fixture-capture")
    try:
        print(f"tap ({x}, {y}) {why}")
        c.tap(float(x), float(y))
    finally:
        c.close()
    time.sleep(wait)
subprocess.run([sys.executable, os.path.join(ROOT, "tools", "capture_screen.py"), name], check=False)
