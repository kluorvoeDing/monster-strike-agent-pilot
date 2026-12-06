"""
Record the current phone screen for offline replay: screenshot + OCR, no taps.
Usage: python3 tools/capture_screen.py <name>   -> tools/fixtures/library/<name>.png/.json
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ms_pilot.core.client import iPhoneClient  # noqa: E402

name = sys.argv[1]
out = os.path.join(ROOT, "tools", "fixtures", "library")
out = os.path.dirname(os.path.join(out, name)); name = os.path.basename(name)
os.makedirs(out, exist_ok=True)
c = iPhoneClient(owner="fixture-capture")
try:
    items = c.get_ocr_items()
    with open(os.path.join(out, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    im = c.get_screenshot_image()
    if im:
        im.save(os.path.join(out, f"{name}.png"))
    print(f"{name}: {len(items)} items")
    for it in items:
        print(f"  {it['text']!r} ({it['x']:.3f}, {it['y']:.3f})")
finally:
    c.close()
