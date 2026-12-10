"""
用 Gemini 離線自動標註戰鬥畫面（8 類）→ YOLO 資料集。只讀 ml_work/、只寫 ml_work/，不碰手機。
**label 會花 API 費用**；convert、audit 不花錢。

前置：python3 tools/vision/build_dataset.py（產生 ml_work/images/<stem>.jpg 和 meta.json）。
送給 API 的是 ml_work/images/ 裡寬 750 的圖（不是來源原圖），所以 box_2d 和 YOLO 標註都對得上同一張圖。

子命令：
  label    呼叫 API：每張快取到 ml_work/labels_raw/<stem>.json（同模型、同 prompt 版本已存在就跳過，可續跑；--force 重標）
           python3 tools/vision/auto_label_gemini.py label --limit 1 --stems <stem>
           python3 tools/vision/auto_label_gemini.py label --match 'terrain__|board__' --limit 10
           python3 tools/vision/auto_label_gemini.py label                       # 全部（會花錢）
  convert  labels_raw → ml_work/dataset/{images,labels}/{train,val} ＋ data.yaml（group split 85/15）
           python3 tools/vision/auto_label_gemini.py convert [--val 0.15] [--seed 0]
  audit    把框畫回原圖做聯絡表（預設 ml_work/audit_pilot.jpg）
           python3 tools/vision/auto_label_gemini.py audit [--out PATH] [--limit N] [--stems a,b] [--match RE]

v2（11 類，加 --version v2；預設 v1，行為不變）：
  圖／manifest 來自 build_dataset.py --version v2（ml_work/dataset_v2/pool、manifest.json），快取放 ml_work/labels_raw_v2/，
  convert 輸出 ml_work/dataset_v2/{images,labels}/{train,val}＋data.yaml（11 類）。split 沿用 manifest（v1 的 560 張沿用 v1 train/val、
  新圖依場次分組），--resplit 才改成「類別感知」貪婪切法。
  python3 tools/vision/auto_label_gemini.py label --version v2 --pilot --dry-run   只看會送哪些（不呼叫 API）
  python3 tools/vision/auto_label_gemini.py label --version v2 --pilot             只標先導 12 張（pilot.json；花錢）
  python3 tools/vision/auto_label_gemini.py audit --version v2 --pilot             疊框抽檢圖 → ml_work/audit_pilot_v2.jpg
  python3 tools/vision/auto_label_gemini.py label --version v2                     全量（約 700+ 張，花錢；斷點續跑，已標的跳過）
  python3 tools/vision/auto_label_gemini.py convert --version v2
v2 的 thinking level 預設 low（gemini-3.8-flash 對 minimal 回 HTTP 400），不用另外加 --thinking-level。
注意：v1 的 560 張也要用 11 類重標（不然盾牌／傷害壁／愛心在那些圖上會變成假陰性），所以全量＝整個 manifest。

v3（12 類＝v2＋ally，加 --version v3；v1／v2 行為不變）：
  圖／manifest 來自 build_dataset.py --version v3（ml_work/dataset_v3/pool、manifest.json、holdout_groups.json），快取放 ml_work/labels_raw_v3/，
  prompt v6。convert 另套 v3 專用後處理 postfilter_v3：ml_work/dataset_v3/label_overrides.json（人工修正，重標後仍生效）、
  gravity 半徑 > 310 u 丟掉（同 terrain.GRAVITY_MAX_R）、ally 框中心在 field 外 25 u 以上或在下方卡片列就丟。
  convert 會檢查 holdout_groups.json 的房間全部在 val（否則停）；v3 不能 --resplit。
  python3 tools/vision/auto_label_gemini.py label --version v3 --pilot [--dry-run]
  python3 tools/vision/auto_label_gemini.py label --version v3 --limit 200     分批全量（斷點續跑）
  python3 tools/vision/auto_label_gemini.py convert --version v3
  python3 tools/vision/audit_v3.py；python3 tools/vision/ally_qa_v3.py；python3 tools/vision/eval_onnx_v3.py --onnx ...

金鑰從 .env 的 GEMINI_API_KEY 讀，任何輸出（含例外訊息、快取檔）都不會出現金鑰原文。
"""
import argparse
import json
import os
import random
import re
import shutil
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = os.path.join(HERE, "ml_work")
IMG_DIR = os.path.join(WORK, "images")
RAW_DIR = os.path.join(WORK, "labels_raw")
DS_DIR = os.path.join(WORK, "dataset")
META = os.path.join(WORK, "meta.json")
ENV = os.path.join(HERE, ".env")

CLASSES = ["boss", "enemy", "weakpoint", "move_panel", "warp", "block", "mine", "gravity"]   # 順序固定，不可變動
DEFAULT_MODEL = "gemini-3.8-flash"
PROMPT_VERSION = 3
MIN_PX = 3            # 框的寬或高小於這麼多像素（750 寬圖上）就丟掉
# gravity 後處理（postfilter）：框內接橢圓的外圈（0.55～0.97 半徑）洋紅色像素佔比超過這個就丟。
# 2026-12-07 先導量到：真的重力護罩（獸族，白色泡泡）≤0.026；無陷阱書庫關的粉紅圓 0.127～0.242。
GRAVITY_MAGENTA_MAX = 0.08
# block 後處理：框中間 2/3 裡「亮又鮮豔」（max>170 且 max-min>70）的像素佔比超過這個就丟（發光圖案的地板，不是方塊）。
# 2026-12-07 先導量到：roa 的弱點板 0.245～0.281（v1、v3 都被標成 block）；訓練冒險的真方塊 0.0。
BLOCK_VIVID_MAX = 0.12

# v2（2026-12-07 先導 10 張驗收後）：v1 在 roa 把發光的弱點板標成 block、把圓形瞄準圈標成 weakpoint、
# 把粉紅半透明圓（無陷阱書庫關也有）標成 gravity、BOSS 框吞掉旁邊有自己小血條的小怪、把沒有大血條的小怪標成 boss。
# v3：v2 仍把粉紅圓標成 gravity → NEVER 清單再寫一次；另加 postfilter 擋（convert／audit 用，不改 labels_raw）。
PROMPT = """You are labeling object-detection training data for the mobile game Monster Strike (モンスト).
The image is ONE in-battle gameplay screenshot (portrait, cropped to the game area, 750 px wide).
The battlefield is the large area in the middle; the bottom panel (orange/gold, character cards, HP bar) and the
top HUD are NOT part of the battlefield.

Detect every visible instance of these 8 classes ON THE BATTLEFIELD and return a tight box for each:

- boss: the large BOSS / mid-boss creature body itself (only the body; NOT its big HP bar at the top of the screen,
  NOT any UI text such as "BOSS"). A boss exists only when the top of the screen shows the big wide boss HP bar
  (marked "BOSS" or "ENEMY"). A boss NEVER has a small HP bar of its own under it.
- enemy: an ordinary (non-boss) enemy monster body. Ordinary enemies have a small HP bar (short rounded bar, often
  with an element icon at its left end) right under their feet; box only the body, NOT that small HP bar.
  EVERY monster with its own small HP bar is a separate `enemy`, even if it is large, stands right next to or
  overlaps the boss, sits inside the same barrier circle as the boss, or is covered by damage numbers/effects.
  Use exactly one `enemy` box per small HP bar: never merge two neighbouring enemies into one box, and never
  include such enemies inside the boss box.
- weakpoint: a weak-point marker on a boss or enemy: a bright yellow / orange glowing TRIANGLE or arrowhead
  (looks like ▷ ◁ △ ▽, often with a small blue/white core). Box only the triangle.
  NOT a weakpoint: round crosshair / lock-on / aiming reticles (circular rings with small arrows), yellow
  number circles, glowing yellow orbs.
- move_panel: a dark-grey square floor plate (may be rotated) with bright orange arrow / chevron marks on it
  (e.g. ◀◀◀); balls passing over it are pushed in the arrow direction.
- warp: a purple / pink swirling vortex hole (warp / teleport hole).
- block: a raised solid 3D cube of terrain (dark-grey metal or stone, often studded / pyramid-faced) that balls
  bounce off. NOT a block: flat floor tiles or plates that show a glowing emblem or icon (triangle, swirl, shield,
  sword, etc.) or have a beam of light rising from them — those are power-up floor panels, do not label them at
  all. Round metal discs (transfer-wall exits) are not blocks either.
- mine: a small glowing red / orange mine object that shows a countdown number. Yellow glowing orbs or yellow
  number circles (photons, counters) are NOT mines.
- gravity: a gravity barrier: a semi-transparent pale white / light-green glassy BUBBLE around an enemy or boss,
  usually with crackling electric sparks on its rim. Box the whole circle.
  NOT gravity: flat pink / magenta / red translucent circles on the floor around enemies — do not label those.

NEVER label any of the following:
- the player's 4 balls / characters (round character portraits, usually with a "1st", "2nd", "3rd", "4th" or
  "1P", "2P", "3P", "4P" tag above them) — these are NOT enemies;
- the character cards, HP bar, item counters or buttons in the bottom panel;
- the top HUD, the big BOSS / ENEMY HP bar, the stage counter;
- small HP bars under enemies, damage numbers, combo/"Hits" text, attack-turn numbers, effect text, sparkles,
  coins, items, hearts, lasers and other visual effects;
- pink / magenta / red translucent circles around enemies (they are NOT gravity barriers, even when every enemy
  has one); only the pale white / light-green glassy bubble is `gravity`.

Rules:
- box_2d is [ymin, xmin, ymax, xmax] normalized to 0-1000 relative to the whole image.
- One entry per object instance. Do not return duplicate boxes for the same object.
- Only label what you can actually see. If a class is not present, do not output it.
  If nothing is present, return an empty array [].
"""


# ---------------- v2（11 類）。apply_version("v2") 會換掉下面這些模組層級變數；v1 完全不變 ----------------
CLASSES_V1 = list(CLASSES)
CLASSES_V2 = CLASSES_V1 + ["shield", "damage_wall", "heart"]         # 0～7 順序不可動
PROMPT_VERSION_V1 = PROMPT_VERSION
PROMPT_V1 = PROMPT
PROMPT_VERSION_V2 = 5      # v5（2026-12-08 先導驗收）：gravity 要看得到填色玻璃泡泡、細白外框圈不算；盾徽／劍徽方板不算 shield；非紅橘的牆面發光帶不算 damage_wall
DEFAULT_THINKING_V2 = "low"   # gemini-3.8-flash 拒絕 minimal（HTTP 400），v2 預設 low；v1 維持原行為
V2_DIR = os.path.join(WORK, "dataset_v2")
MANIFEST_V2 = os.path.join(V2_DIR, "manifest.json")
PILOT_V2 = os.path.join(V2_DIR, "pilot.json")
VERSION = "v1"
STRICT_BOX = False        # v2：框座標超出 0～1000 太多（>BOX_SLACK）就視為不合法，而不是默默夾住
BOX_SLACK = 10

PROMPT_V2 = """You are labeling object-detection training data for the mobile game Monster Strike (モンスト).
The image is ONE in-battle gameplay screenshot (portrait, cropped to the game area, 750 px wide).
The battlefield is the large area in the middle; the bottom panel (orange/gold, character cards, HP bar) and the
top HUD are NOT part of the battlefield.

Detect every visible instance of these 11 classes ON THE BATTLEFIELD and return a tight box for each:

- boss: the large BOSS / mid-boss creature body itself (only the body; NOT its big HP bar at the top of the screen,
  NOT any UI text such as "BOSS"). A boss exists only when the top of the screen shows the big wide boss HP bar
  (marked "BOSS" or "ENEMY"). A boss NEVER has a small HP bar of its own under it.
- enemy: an ordinary (non-boss) enemy monster body. Ordinary enemies have a small HP bar (short rounded bar, often
  with an element icon at its left end) right under their feet; box only the body, NOT that small HP bar.
  EVERY monster with its own small HP bar is a separate `enemy`, even if it is large, stands right next to or
  overlaps the boss, sits inside the same barrier circle as the boss, or is covered by damage numbers/effects.
  Use exactly one `enemy` box per small HP bar: never merge two neighbouring enemies into one box, and never
  include such enemies inside the boss box.
- weakpoint: a weak-point marker on a boss or enemy: a bright yellow / orange glowing TRIANGLE or arrowhead
  (looks like ▷ ◁ △ ▽, often with a small blue/white core). Box only the triangle.
  NOT a weakpoint: round crosshair / lock-on / aiming reticles (circular rings with small arrows), yellow
  number circles, glowing yellow orbs.
- move_panel: a dark-grey square floor plate (may be rotated) with bright orange arrow / chevron marks on it
  (e.g. ◀◀◀); balls passing over it are pushed in the arrow direction.
- warp: a purple / pink swirling vortex hole (warp / teleport hole).
- block: a raised solid 3D cube of terrain (dark-grey metal or stone, often studded / pyramid-faced) that balls
  bounce off. NOT a block: flat floor tiles or plates that show a glowing emblem or icon (triangle, swirl, shield,
  sword, etc.) or have a beam of light rising from them — those are power-up floor panels, do not label them at
  all. Round metal discs (transfer-wall exits) are not blocks either.
- mine: a small glowing red / orange mine object that shows a countdown number. Yellow glowing orbs or yellow
  number circles (photons, counters) are NOT mines.
- gravity: a gravity barrier: a semi-transparent pale white / light-green glassy BUBBLE around an enemy or boss,
  usually with crackling electric sparks on its rim. Box the whole circle.
  Label gravity ONLY when you can see a FILLED glassy bubble (the inside looks milky / frosted) together with a bright
  rim or electric sparks. NOT gravity: flat pink / magenta / red / orange translucent discs on the floor around enemies;
  thin plain white or pale outline-only rings around enemies (attack-range markers, the inside is unchanged); the
  monster itself. If unsure, do not label gravity.
- shield: a solid defensive SHIELD object standing on the battlefield that blocks / deflects the player's balls:
  bit-shields, barrier shields and shield cards (metallic silver / blue / gold, heater- or kite-shaped, sometimes with
  small wings, usually floating beside or in front of a boss or enemy, sometimes with a small countdown number under it).
  Box the shield itself. NOT a shield: small shield-shaped status icons attached next to a player's ball or beside the
  "1st/2nd/3rd/4th" tag, shield-shaped icons on HP bars or cards, the pale glassy gravity bubble, stone block cubes,
  flat floor panels with a shield emblem; square grey stone / metal tiles showing a shield crest (any colour, e.g. a red /
  orange crest) or a sword — those are power-up item panels, never `shield` (and never `block`). If unsure, do not
  label shield.
- damage_wall: a damage wall: a glowing red / orange (sometimes electric) LONG STRIP attached to the inside edge of the
  battlefield (top, bottom, left or right wall) that hurts balls touching it. Box the whole strip along the wall.
  NOT a damage wall: the ordinary stage frame, pillars, stone walls and borders; fire / lava / red background art of the
  stage; laser beams or attack effects crossing the field; red damage numbers; green / blue / yellow / white glowing
  strips or flashes along a wall. If unsure, do not label damage_wall.
- heart: a red heart-shaped recovery item (small, large or golden heart) lying on the battlefield that heals the party
  when a ball touches it. Box the heart itself. NOT a heart: gray / stone panels or slabs engraved with a heart emblem,
  the heart-shaped button in the bottom panel, hearts inside character portraits, red damage numbers, red balls.

NEVER label any of the following:
- the player's 4 balls / characters (round character portraits, usually with a "1st", "2nd", "3rd", "4th" or
  "1P", "2P", "3P", "4P" tag above them) — these are NOT enemies;
- the character cards, HP bar, item counters or buttons in the bottom team panel;
- the top HUD, the big BOSS / ENEMY HP bar, the stage counter;
- small HP bars under enemies, damage numbers, combo/"Hits" text, attack-turn numbers, effect text, sparkles,
  coins, lasers and other visual effects (hearts are labeled ONLY when they are the red recovery item described above);
- pink / magenta / red translucent circles around enemies (they are NOT gravity barriers, even when every enemy
  has one); only the pale white / light-green glassy bubble is `gravity`.

Rules:
- box_2d is [ymin, xmin, ymax, xmax] normalized to 0-1000 relative to the whole image.
- label must be exactly one of: boss, enemy, weakpoint, move_panel, warp, block, mine, gravity, shield, damage_wall, heart.
- Output strictly a JSON array, nothing else.
- One entry per object instance. Do not return duplicate boxes for the same object.
- Only label what you can actually see. If a class is not present, do not output it.
  If nothing is present, return an empty array [].
"""


# ---------------- v3（12 類＝v2＋ally，2026-12-10）。只在 --version v3 生效；v1／v2 的常數、prompt、後處理都不動 ----------------
CLASSES_V3 = CLASSES_V2 + ["ally"]                                    # 0～10 與 v2 相同，11 新增
PROMPT_VERSION_V3 = 6      # v6：加 ally（我方彈珠本體）；地雷改成綠色齒輪狀地雷（球身邊繞的灰色小地雷不標）；傷害壁接受紅橘黃白連續發光帶；
                           # 重力護罩接受帶電火花的藍白圓圈（內部不一定霧化）
V3_DIR = os.path.join(WORK, "dataset_v3")
MANIFEST_V3 = os.path.join(V3_DIR, "manifest.json")
PILOT_V3 = os.path.join(V3_DIR, "pilot.json")
HOLDOUT_V3 = os.path.join(V3_DIR, "holdout_groups.json")
OVERRIDES_V3 = os.path.join(V3_DIR, "label_overrides.json")
GRAVITY_MAX_R_V3 = 310.0   # u；和 ms/battle/terrain.GRAVITY_MAX_R 相同：罩住大半個戰場的是招式特效，不是重力護罩（v3 後處理才用）
# ally 後處理（v3）：球心只會在各裝置 field 裡（devices.PROFILES[*]["field"]，球心可到範圍），框中心離 field 超過這麼多 u 就丟；
# 中心落在下方隊伍卡片列（iPhone 8 的 985 u，別台依 field 平移）也丟（卡片頭像不是球）。
ALLY_FIELD_MARGIN = 25.0
CARD_STRIP_Y_IP8 = 985.0
IP8_FIELD_Y0 = 0.12766 * 1334
# damage_wall 後處理（v3）：BOSS／ENEMY 大血條下緣、下方面板上緣的細亮線被標成 damage_wall（prompt v6 在舊關卡 reizetsu／roa 的系統性誤標）。
# 2026-12-10 全量 959 張量到：舊圖這種框 21 個全是「沒碰到左牆（x0 > 0.10）、高 13～34 u、在 field 上緣 +10 u 以上（或下緣 −10 u 以下且沒碰到右牆
# x1 < 0.90）」；新圖真的上牆傷害壁 x0 ≤ 0.09（2 個例外 x0 0.11／0.20 但高 38 u）、下牆真的會碰到某一邊牆。四條同時成立才丟。
DW_EDGE_X0 = 100           # box_2d 的 0～1000
DW_EDGE_X1 = 900
DW_EDGE_MAX_H = 35.0       # u
DW_EDGE_BAND = 10.0        # u

PROMPT_V3 = """You are labeling object-detection training data for the mobile game Monster Strike (モンスト).
The image is ONE in-battle gameplay screenshot (portrait, cropped to the game area, 750 px wide).
The battlefield is the large area in the middle; the bottom panel (orange/gold, character cards, HP bar) and the
top HUD (big BOSS / ENEMY HP bar) are NOT part of the battlefield.

Detect every visible instance of these 12 classes ON THE BATTLEFIELD and return a tight box for each:

- boss: the large BOSS / mid-boss creature body itself (only the body; NOT its big HP bar at the top of the screen,
  NOT any UI text such as "BOSS"). A boss exists only when the top of the screen shows the big wide boss HP bar
  (marked "BOSS" or "ENEMY"). A boss NEVER has a small HP bar of its own under it.
- enemy: an ordinary (non-boss) enemy monster body. Ordinary enemies have a small HP bar (short rounded bar, often
  with an element icon at its left end) right under their feet; box only the body, NOT that small HP bar.
  EVERY monster with its own small HP bar is a separate `enemy`, even if it is large, stands right next to or
  overlaps the boss, sits inside the same barrier circle as the boss, or is covered by damage numbers/effects.
  Use exactly one `enemy` box per small HP bar: never merge two neighbouring enemies into one box, and never
  include such enemies inside the boss box.
- weakpoint: a weak-point marker on a boss or enemy: a bright yellow / orange glowing TRIANGLE or arrowhead
  (looks like ▷ ◁ △ ▽, often with a small blue/white core). Box only the triangle.
  NOT a weakpoint: round crosshair / lock-on / aiming reticles (circular rings with small arrows), yellow
  number circles, glowing yellow orbs.
- move_panel: a dark-grey square floor plate (may be rotated) with bright orange arrow / chevron marks on it
  (e.g. ◀◀◀); balls passing over it are pushed in the arrow direction.
- warp: a purple / pink swirling vortex hole (warp / teleport hole).
- block: a raised solid 3D cube of terrain (dark-grey metal or stone, often studded / pyramid-faced) that balls
  bounce off. NOT a block: flat floor tiles or plates that show a glowing emblem or icon (triangle, swirl, shield,
  sword, slash, etc.) or have a beam of light rising from them — those are power-up floor panels, do not label them
  at all. Round metal discs (transfer-wall exits) are not blocks either.
- mine: a land mine lying on the battlefield: a lime-green / yellow-green spiked, gear- or cog-shaped object with a
  round green "eye" / lens in its centre, usually with a small number next to it. Box each mine separately.
  NOT a mine: the small dark-grey / steel spiked balls that cluster around or circle a player's marble (mines already
  collected by that marble — part of the marble, do not label them at all); yellow glowing orbs or yellow number
  circles (photons, counters); round golden ornaments or fruit on the floor.
- gravity: a gravity barrier: a large circle around an enemy or boss whose rim is a bright white / light-blue /
  light-green glowing ring with crackling electric sparks or lightning; the inside may be milky / frosted or almost
  transparent. Box the whole circle.
  NOT gravity: flat pink / magenta / red / orange translucent discs on the floor around enemies; thin plain rings
  WITHOUT electric sparks (attack-range markers); a huge white flash / explosion effect covering most of the
  battlefield; the monster itself. If unsure, do not label gravity.
- shield: a solid defensive SHIELD object standing on the battlefield that blocks / deflects the player's balls:
  bit-shields, barrier shields and shield cards (metallic silver / blue / gold, heater- or kite-shaped, sometimes with
  small wings, usually floating beside or in front of a boss or enemy, sometimes with a small countdown number under it).
  Box the shield itself. NOT a shield: small shield-shaped status icons attached next to a player's ball or beside the
  "1st/2nd/3rd/4th" tag, shield-shaped icons on HP bars or cards, the gravity barrier, stone block cubes,
  flat floor panels with a shield emblem; square grey stone / metal tiles showing a shield crest (any colour, e.g. a red /
  orange crest), a sword or a slash mark — those are power-up item panels, never `shield` (and never `block`).
  If unsure, do not label shield.
- damage_wall: a damage wall: a long, continuous glowing energy STRIP covering (part of) the inside edge of the
  battlefield (top, bottom, left or right wall) that hurts balls touching it. Its colour shows the element: red /
  orange / fiery (fire), bright yellow / white-gold electric glow (light), and sometimes blue, green or purple. It stays
  along the wall in every frame. Box the whole strip along that wall (one box per wall side).
  NOT a damage wall: the ordinary stage frame, pillars, stone walls, borders and wall decorations (gift boxes, lights,
  trees, stars); fire / lava / red background art of the stage; short flashes or sparks where a ball just hit the wall;
  laser beams or attack effects crossing the field; red damage numbers. If unsure, do not label damage_wall.
- heart: a red heart-shaped recovery item (small, large or golden heart) lying on the battlefield that heals the party
  when a ball touches it. Box the heart itself. NOT a heart: gray / stone panels or slabs engraved with a heart emblem,
  the heart-shaped button in the bottom panel, hearts inside character portraits, red damage numbers, red balls or
  red round ornaments / apples.
- ally: one of the PLAYER's marbles (balls) on the battlefield — there are normally 4 (in co-op some belong to
  team-mates; all of them are `ally`). Each is a round chibi character portrait in a circle (often with a coloured
  glow ring), about 70-90 px across in this 750-px-wide image, usually with a "1st" / "2nd" / "3rd" / "4th" (or "1P"-"4P")
  tag just above it. Box ONLY the round marble body (not the tag above it, not orbiting mines, sparks or
  effects around it). Label it even when the tag is hidden or cut off — e.g. a marble pressed against the top wall
  right under the BOSS / ENEMY HP bar, a marble partly covered by an enemy, the boss or effects. One box per marble.
  NOT ally: enemies or the boss (they have HP bars / are much bigger), the character cards / portraits in the bottom
  team panel, HUD icons, turn-order icons, item icons.

NEVER label any of the following:
- the character cards, HP bar, item counters or buttons in the bottom team panel;
- the top HUD, the big BOSS / ENEMY HP bar, the stage counter;
- small HP bars under enemies, damage numbers, combo/"Hits" text, attack-turn numbers, effect text, sparkles,
  coins, lasers and other visual effects (hearts are labeled ONLY when they are the red recovery item described above);
- pink / magenta / red translucent circles around enemies (they are NOT gravity barriers, even when every enemy
  has one).

Rules:
- box_2d is [ymin, xmin, ymax, xmax] normalized to 0-1000 relative to the whole image.
- label must be exactly one of: boss, enemy, weakpoint, move_panel, warp, block, mine, gravity, shield, damage_wall,
  heart, ally.
- Output strictly a JSON array, nothing else.
- One entry per object instance. Do not return duplicate boxes for the same object.
- Only label what you can actually see. If a class is not present, do not output it.
  If nothing is present, return an empty array [].
"""


def apply_version(v: str) -> None:
    """v2：換成 11 類、v2 的目錄、prompt 與快取版本（快取放 labels_raw_v2，不會和 v1 混）。v3：12 類、dataset_v3、labels_raw_v3。"""
    global CLASSES, PROMPT, PROMPT_VERSION, IMG_DIR, RAW_DIR, DS_DIR, META, VERSION, STRICT_BOX, COLORS
    VERSION = v
    if v == "v3":
        CLASSES, PROMPT, PROMPT_VERSION = list(CLASSES_V3), PROMPT_V3, PROMPT_VERSION_V3
        IMG_DIR = os.path.join(V3_DIR, "pool")
        RAW_DIR = os.path.join(WORK, "labels_raw_v3")
        DS_DIR = V3_DIR
        META = MANIFEST_V3
        STRICT_BOX = True
        COLORS = dict(COLORS_V1, shield=(80, 160, 255), damage_wall=(255, 90, 0), heart=(255, 105, 180), ally=(255, 255, 255))
        return
    if v != "v2":
        return
    CLASSES, PROMPT, PROMPT_VERSION = list(CLASSES_V2), PROMPT_V2, PROMPT_VERSION_V2
    IMG_DIR = os.path.join(V2_DIR, "pool")
    RAW_DIR = os.path.join(WORK, "labels_raw_v2")
    DS_DIR = V2_DIR
    META = MANIFEST_V2
    STRICT_BOX = True
    COLORS = dict(COLORS_V1, shield=(80, 160, 255), damage_wall=(255, 90, 0), heart=(255, 105, 180))


def pilot_stems() -> List[str]:
    if VERSION == "v3":
        if not os.path.exists(PILOT_V3):
            sys.exit("找不到 ml_work/dataset_v3/pilot.json：先跑 build_dataset.py --version v3 --pilot 12")
        with open(PILOT_V3, encoding="utf-8") as fh:
            return list(json.load(fh)["stems"])
    if not os.path.exists(PILOT_V2):
        sys.exit("找不到 ml_work/dataset_v2/pilot.json：先跑 build_dataset.py --version v2 --pilot 12")
    with open(PILOT_V2, encoding="utf-8") as fh:
        return list(json.load(fh)["stems"])


# ---------------- 金鑰與 .env（不印、不寫） ----------------
def read_env() -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not os.path.exists(ENV):
        return out
    for line in open(ENV, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[7:].strip()
        out[k] = v.strip().strip('"').strip("'")
    return out


_SECRETS: List[str] = []


def mask(s: Any) -> str:
    s = str(s)
    for sec in _SECRETS:
        if sec:
            s = s.replace(sec, "***")
    s = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "***", s)          # 保險：任何像 Google API key 的字串
    s = re.sub(r"(key=)[^&\s'\"]+", r"\1***", s)
    return s


def log(*a: Any) -> None:
    print(mask(" ".join(str(x) for x in a)), flush=True)


# ---------------- 共用 ----------------
def load_meta() -> Dict[str, Any]:
    if not os.path.exists(META):
        sys.exit("找不到 " + os.path.relpath(META, HERE) + "：先跑 python3 tools/vision/build_dataset.py"
                 + (f" --version {VERSION}" if VERSION in ("v2", "v3") else ""))
    with open(META, encoding="utf-8") as fh:
        return json.load(fh)


def select(stems: List[str], args: Any) -> List[str]:
    if getattr(args, "stems", None):
        want = [s.strip() for s in args.stems.split(",") if s.strip()]
        missing = [s for s in want if s not in stems]
        if missing:
            sys.exit(f"meta.json 裡沒有這些 stem：{missing[:5]}")
        stems = want
    if getattr(args, "match", None):
        rx = re.compile(args.match)
        stems = [s for s in stems if rx.search(s)]
    if getattr(args, "pilot", False):
        keep = set(pilot_stems())
        stems = [s for s in stems if s in keep]
    return stems


def group_of(stem: str, meta_img: Optional[Dict[str, Any]]) -> str:
    if meta_img and meta_img.get("split_group"):
        return meta_img["split_group"]
    return "__".join(stem.split("__")[:2])


def validate(objs: Any) -> Tuple[List[Dict[str, Any]], int]:
    """API 回傳 → 合法物件（label 在 CLASSES；v2 另要求座標在 0～1000±10 內、4 個 0～1000 整數、min<max）；回 (物件, 丟掉幾個)。"""
    good, bad = [], 0
    if not isinstance(objs, list):
        return [], 1
    for o in objs:
        try:
            lab = o["label"]
            b = [int(round(float(v))) for v in o["box_2d"]]
        except (KeyError, TypeError, ValueError):
            bad += 1
            continue
        if lab not in CLASSES or len(b) != 4:
            bad += 1
            continue
        if STRICT_BOX and any(v < -BOX_SLACK or v > 1000 + BOX_SLACK for v in b):
            bad += 1
            continue
        y0, x0, y1, x1 = [min(1000, max(0, v)) for v in b]
        if y1 <= y0 or x1 <= x0:
            bad += 1
            continue
        good.append({"label": lab, "box_2d": [y0, x0, y1, x1]})
    return good, bad


def gravity_magenta(img: Any, box: List[int]) -> float:
    """gravity 框內接橢圓外圈（半徑 0.55～0.97）洋紅色像素的比例。img：RGB 的 PIL 圖或陣列。"""
    import numpy as np
    a = np.asarray(img, dtype=np.int16)
    h, w = a.shape[:2]
    y0, x0, y1, x1 = box
    X0, X1 = max(0, int(x0 / 1000 * w)), min(w, int(np.ceil(x1 / 1000 * w)))
    Y0, Y1 = max(0, int(y0 / 1000 * h)), min(h, int(np.ceil(y1 / 1000 * h)))
    if X1 - X0 < 4 or Y1 - Y0 < 4:
        return 0.0
    cx, cy = (x0 + x1) / 2000 * w, (y0 + y1) / 2000 * h
    rx, ry = max(1.0, (x1 - x0) / 2000 * w), max(1.0, (y1 - y0) / 2000 * h)
    yy, xx = np.mgrid[Y0:Y1, X0:X1]
    d = np.sqrt(((xx + 0.5 - cx) / rx) ** 2 + ((yy + 0.5 - cy) / ry) ** 2)
    m = (d > 0.55) & (d < 0.97)
    if not m.any():
        return 0.0
    p = a[Y0:Y1, X0:X1][m]
    r, g, b = p[:, 0], p[:, 1], p[:, 2]
    return float(((r - g > 50) & (b - g > 25)).mean())


def block_vivid(img: Any, box: List[int]) -> float:
    """block 框中間 2/3 裡亮又鮮豔的像素比例（發光圖案、光柱）。"""
    import numpy as np
    a = np.asarray(img, dtype=np.int16)
    h, w = a.shape[:2]
    y0, x0, y1, x1 = box
    X0, X1, Y0, Y1 = int(x0 / 1000 * w), int(x1 / 1000 * w), int(y0 / 1000 * h), int(y1 / 1000 * h)
    dx, dy = (X1 - X0) // 6, (Y1 - Y0) // 6
    p = a[Y0 + dy:Y1 - dy, X0 + dx:X1 - dx].reshape(-1, 3)
    if not len(p):
        return 0.0
    mx, mn = p.max(1), p.min(1)
    return float(((mx > 170) & (mx - mn > 70)).mean())


def postfilter(objs: List[Dict[str, Any]], img_path: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Gemini 改不掉的系統性誤標，在轉 YOLO 前丟掉（labels_raw 保留原樣）。回 (留下, 丟掉＋原因)。
    兩條，都只看框內顏色、和裝置尺寸無關：粉紅／洋紅的圓被標成 gravity（GRAVITY_MAGENTA_MAX）；
    發光圖案的地板（roa 弱點板）被標成 block（BLOCK_VIVID_MAX，prompt v2/v3 只修好一半，重跑會再出現）。"""
    if not any(o["label"] in ("gravity", "block") for o in objs):
        return objs, []
    from PIL import Image
    with Image.open(img_path) as im:
        img = im.convert("RGB")
    keep, drop = [], []
    for o in objs:
        if o["label"] == "gravity":
            v = gravity_magenta(img, o["box_2d"])
            if v > GRAVITY_MAGENTA_MAX:
                drop.append(dict(o, why=f"gravity 外圈洋紅 {v:.2f}"))
                continue
        elif o["label"] == "block":
            v = block_vivid(img, o["box_2d"])
            if v > BLOCK_VIVID_MAX:
                drop.append(dict(o, why=f"block 發光圖案 {v:.2f}"))
                continue
        keep.append(o)
    return keep, drop


def _iou(a: List[float], b: List[float]) -> float:
    y0, x0, y1, x1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, y1 - y0) * max(0.0, x1 - x0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


_OVR: Dict[str, Any] = {}


def load_overrides() -> Dict[str, List[Dict[str, Any]]]:
    """v3 的人工修正（ml_work/dataset_v3/label_overrides.json）：{"drop": [{stem, label, near_box_2d?, iou_min?, why}], "add": [{stem, label, box_2d, why}]}。
    重標（labels_raw_v3 換新）之後仍然生效：drop 用類別＋和參考框的 IoU 比對，不靠框座標完全相同。"""
    if "v" not in _OVR:
        d: Dict[str, Any] = {}
        if os.path.exists(OVERRIDES_V3):
            with open(OVERRIDES_V3, encoding="utf-8") as fh:
                d = json.load(fh)
        by: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(lambda: {"drop": [], "add": []})
        for k in ("drop", "add"):
            for r in d.get(k, []):
                by[r["stem"]][k].append(r)
        _OVR["v"] = by
    return _OVR["v"]


def _shift_u(dev: Optional[str], H: int) -> Tuple[Optional[Tuple[float, float, float, float]], float]:
    """裝置 → (field 的 x0, x1, y0, y1（像素，寬 750 的圖）, 對 iPhone 8 的 y 平移 u)。認不得裝置回 (None, 0)。"""
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    from ms.core.devices import PROFILES
    p = PROFILES.get(dev or "")
    if not p or not p.get("field"):
        return None, 0.0
    fx0, fx1, fy0, fy1 = p["field"]
    return (fx0 * 750, fx1 * 750, fy0 * H, fy1 * H), fy0 * H - IP8_FIELD_Y0


def postfilter_v3(objs: List[Dict[str, Any]], stem: str, mi: Optional[Dict[str, Any]], W: int, H: int
                  ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """v3 專用後處理（v1／v2 不呼叫）：label_overrides.json、gravity 半徑 > GRAVITY_MAX_R_V3、血條／面板邊緣細線的 damage_wall、
    ally 框中心在 field 外或卡片列。"""
    ov = load_overrides().get(stem, {"drop": [], "add": []})
    field, shift = _shift_u((mi or {}).get("dev"), H)
    keep, drop = [], []
    for o in objs:
        b = o["box_2d"]
        hit = next((r for r in ov["drop"] if r["label"] == o["label"] and
                    ("near_box_2d" not in r or _iou(b, r["near_box_2d"]) >= float(r.get("iou_min", 0.3)))), None)
        if hit:
            drop.append(dict(o, why="override: " + hit.get("why", "")))
            continue
        if o["label"] == "gravity":
            r = ((b[3] - b[1]) / 1000 * W + (b[2] - b[0]) / 1000 * H) / 4       # 框半寬、半高平均（u；圖寬 750＝遊戲座標）
            if r > GRAVITY_MAX_R_V3:
                drop.append(dict(o, why=f"gravity 半徑 {r:.0f}u > {GRAVITY_MAX_R_V3:.0f}"))
                continue
        if o["label"] == "damage_wall" and field:
            ycen, hh = (b[0] + b[2]) / 2000 * H, (b[2] - b[0]) / 1000 * H
            horiz = (b[3] - b[1]) / 1000 * W > hh
            top = ycen < field[2] + DW_EDGE_BAND
            bottom = ycen > field[3] - DW_EDGE_BAND and b[3] < DW_EDGE_X1
            if horiz and hh < DW_EDGE_MAX_H and b[1] > DW_EDGE_X0 and (top or bottom):
                drop.append(dict(o, why=f"damage_wall 是{'上方血條下緣' if top else '下方面板上緣'}細線（高 {hh:.0f}u）"))
                continue
        if o["label"] == "ally" and field:
            cx, cy = (b[1] + b[3]) / 2000 * W, (b[0] + b[2]) / 2000 * H
            m = ALLY_FIELD_MARGIN
            if cy > CARD_STRIP_Y_IP8 + shift:
                drop.append(dict(o, why=f"ally 在卡片列（y {cy:.0f}）"))
                continue
            if not (field[0] - m <= cx <= field[1] + m and field[2] - m <= cy <= field[3] + m):
                drop.append(dict(o, why=f"ally 中心在 field 外（{cx:.0f},{cy:.0f}）"))
                continue
        keep.append(o)
    for r in ov["add"]:
        keep.append({"label": r["label"], "box_2d": list(r["box_2d"])})
    return keep, drop


def atomic_json(path: str, obj: Any) -> None:
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------- label ----------------
def cache_ok(stem: str, model: str) -> bool:
    """快取要同一個模型、同一版 prompt 才算（換模型全量重跑時，不能默默沿用別的模型標的）。"""
    p = os.path.join(RAW_DIR, stem + ".json")
    try:
        with open(p, encoding="utf-8") as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return False
    return rec.get("model") == model and rec.get("prompt_version") == PROMPT_VERSION


class Fatal(Exception):
    pass


def response_schema(types: Any) -> Any:
    return types.Schema(
        type=types.Type.ARRAY,
        items=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "label": types.Schema(type=types.Type.STRING, enum=list(CLASSES)),
                "box_2d": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.INTEGER),
                                       min_items=4, max_items=4),
            },
            required=["label", "box_2d"],
            property_ordering=["label", "box_2d"],
        ),
    )


def cmd_label(args: Any) -> None:
    env = read_env()
    key = os.environ.get("GEMINI_API_KEY") or env.get("GEMINI_API_KEY")
    if not key and not args.dry_run:
        sys.exit(".env 沒有 GEMINI_API_KEY")
    if key:
        _SECRETS.append(key)
    model = args.model or os.environ.get("GEMINI_VISION_MODEL") or env.get("GEMINI_VISION_MODEL") or DEFAULT_MODEL

    meta = load_meta()
    stems = select([i["stem"] for i in meta["images"]], args)
    os.makedirs(RAW_DIR, exist_ok=True)
    todo = [s for s in stems if args.force or not cache_ok(s, model)]
    cached = len(stems) - len(todo)
    if args.limit:
        todo = todo[:args.limit]
    log(f"版本 {VERSION}（{len(CLASSES)} 類，prompt v{PROMPT_VERSION}）　模型 {model}　選到 {len(stems)} 張　已有快取 {cached}"
        f"　這次要送 {len(todo)} 張　workers {args.workers}　快取目錄 {os.path.relpath(RAW_DIR, HERE)}")
    if args.dry_run:
        for s_ in todo[:30]:
            log("  會送：", s_)
        log("（dry-run：沒呼叫 API）")
        return
    if not todo:
        return

    from google import genai
    from google.genai import errors, types

    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=args.timeout * 1000))
    cfg_kw: Dict[str, Any] = dict(
        system_instruction=None,
        response_mime_type="application/json",
        response_schema=response_schema(types),
        temperature=args.temperature,
        max_output_tokens=8192,
    )
    # 省錢：Gemini 2.x 用 thinking_budget=0 關掉 thinking；3 以後用 thinking_level（v1 預設 minimal、v2 預設 low）
    level = args.thinking_level or (None if re.match(r"(models/)?gemini-[12]", model)
                                    else (DEFAULT_THINKING_V2 if VERSION in ("v2", "v3") else "minimal"))
    if level and level != "none":
        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level=level.upper())
    elif args.thinking_budget >= 0 and level != "none":
        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_budget=args.thinking_budget)
    if args.media_resolution:
        cfg_kw["media_resolution"] = getattr(types.MediaResolution, "MEDIA_RESOLUTION_" + args.media_resolution.upper())
    cfg = types.GenerateContentConfig(**cfg_kw)
    stop = threading.Event()
    usage = Counter()
    lock = threading.Lock()

    def one(stem: str) -> str:
        if stop.is_set():
            return "skipped"
        path = os.path.join(IMG_DIR, stem + ".jpg")
        with open(path, "rb") as fh:
            data = fh.read()
        parts = [types.Part.from_bytes(data=data, mime_type="image/jpeg"), PROMPT]
        last = ""
        for attempt in range(args.retries + 1):
            if stop.is_set():
                return "skipped"
            t0 = time.time()
            try:
                resp = client.models.generate_content(model=model, contents=parts, config=cfg)
            except errors.APIError as e:
                code = getattr(e, "code", None)
                last = f"HTTP {code}: {mask(e)}"
                if code in (429, 500, 502, 503, 504) or code is None:
                    pass
                else:                                  # 400／401／403／404：金鑰、權限、參數錯，重試沒用 → 全部停
                    stop.set()
                    raise Fatal(last)
            except Exception as e:  # noqa: BLE001     逾時、連線中斷
                last = f"{type(e).__name__}: {mask(e)}"
            else:
                text = resp.text or ""
                try:
                    objs = json.loads(text)
                except ValueError:
                    last = f"JSON 解析失敗（前 200 字）：{mask(text[:200])}"
                    objs = None
                if objs is not None:
                    good, bad = validate(objs)
                    um = getattr(resp, "usage_metadata", None)
                    u = {k: getattr(um, k, None) for k in ("prompt_token_count", "candidates_token_count",
                                                          "thoughts_token_count", "total_token_count")} if um else {}
                    with lock:
                        for k, v in u.items():
                            usage[k] += v or 0
                    rec = {"stem": stem, "model": model, "prompt_version": PROMPT_VERSION,
                           "image": f"images/{stem}.jpg", "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "latency_s": round(time.time() - t0, 2), "usage": u, "n_invalid": bad,
                           "objects": good, "raw_text": text}
                    atomic_json(os.path.join(RAW_DIR, stem + ".json"), rec)
                    return f"ok {len(good)} 個框" + (f"（丟 {bad} 個不合法）" if bad else "")
            if attempt < args.retries:
                delay = min(64.0, 2.0 ** attempt) + random.uniform(0, 1.0)
                log(f"  {stem} 第 {attempt + 1} 次失敗，{delay:.1f}s 後重試：{last}")
                time.sleep(delay)
        return f"fail {last}"

    done = fail = 0
    fatal = None
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(one, s): s for s in todo}
        for fu in as_completed(futs):
            s = futs[fu]
            try:
                r = fu.result()
            except Fatal as e:
                fatal = str(e)
                r = f"FATAL {e}"
            except Exception as e:  # noqa: BLE001
                r = f"fail {type(e).__name__}: {mask(e)}"
            if r.startswith("ok"):
                done += 1
            elif r != "skipped":
                fail += 1
            log(f"[{done + fail}/{len(todo)}] {s}: {r}")
    log(f"完成 {done}　失敗 {fail}　token：{dict(usage)}")
    if fatal:
        log(f"!! 不可重試的錯誤，已停止全部 worker：{fatal}")
        sys.exit(2)


# ---------------- convert ----------------
def yolo_lines(objs: List[Dict[str, Any]], W: int, H: int) -> Tuple[List[str], Counter, int]:
    lines, cnt, drop = [], Counter(), 0
    for o in objs:
        if o.get("label") not in CLASSES:
            drop += 1
            continue
        y0, x0, y1, x1 = [min(1000.0, max(0.0, float(v))) for v in o["box_2d"]]
        if (x1 - x0) / 1000 * W < MIN_PX or (y1 - y0) / 1000 * H < MIN_PX:
            drop += 1
            continue
        c = CLASSES.index(o["label"])
        cx, cy, w, h = (x0 + x1) / 2000, (y0 + y1) / 2000, (x1 - x0) / 1000, (y1 - y0) / 1000
        lines.append(f"{c} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
        cnt[c] += 1
    return lines, cnt, drop


def split_groups(groups: Dict[str, Dict[str, Any]], frac: float, seed: int) -> Tuple[set, List[str]]:
    """貪婪選 val 的 group：先讓每個類別（由少到多）在 val 至少有一組，再用固定種子補到約 frac 的圖數。
    只出現在單一 group 的類別留在 train。"""
    total = sum(g["n"] for g in groups.values())
    target = frac * total
    rng = random.Random(seed)
    names = sorted(groups)
    rng.shuffle(names)
    val: set = set()
    warns: List[str] = []
    n_val = 0
    cls_total = Counter()
    cls_groups: Dict[int, List[str]] = defaultdict(list)
    for g in names:
        for c, k in groups[g]["cls"].items():
            cls_total[c] += k
            cls_groups[c].append(g)
    if len(groups) < 2:
        return val, ["group 少於 2 個，val 會是空的"]
    for c in sorted(cls_total, key=lambda c: cls_total[c]):
        if any(c in groups[g]["cls"] for g in val):
            continue
        if len(cls_groups[c]) < 2:
            warns.append(f"類別 {CLASSES[c]} 只出現在 1 個 group（{cls_groups[c][0]}），留在 train")
            continue
        # 選含這個類別、圖數最少的 group，但不能拿走這類別大部分的框
        cand = sorted((g for g in cls_groups[c] if g not in val), key=lambda g: (groups[g]["n"], g))
        for g in cand:
            if groups[g]["cls"][c] <= 0.5 * cls_total[c] and n_val + groups[g]["n"] <= target * 1.3:
                val.add(g)
                n_val += groups[g]["n"]
                break
        else:
            warns.append(f"類別 {CLASSES[c]} 找不到適合放進 val 的 group")
    for g in names:
        if n_val >= target:
            break
        if g in val:
            continue
        if n_val + groups[g]["n"] > target * 1.15:
            continue
        val.add(g)
        n_val += groups[g]["n"]
    if len(val) == len(groups):          # 不能全部進 val
        val.discard(max(val, key=lambda g: groups[g]["n"]))
    return val, warns


def cmd_convert(args: Any) -> None:
    from PIL import Image
    meta = load_meta()
    by_stem = {i["stem"]: i for i in meta["images"]}
    raws = sorted(f[:-5] for f in os.listdir(RAW_DIR) if f.endswith(".json")) if os.path.isdir(RAW_DIR) else []
    items = []
    bad_files = 0
    for stem in raws:
        img = os.path.join(IMG_DIR, stem + ".jpg")
        if not os.path.exists(img):
            continue
        try:
            with open(os.path.join(RAW_DIR, stem + ".json"), encoding="utf-8") as fh:
                rec = json.load(fh)
        except ValueError:
            bad_files += 1
            continue
        mi = by_stem.get(stem)
        if mi and mi.get("out_size"):
            W, H = mi["out_size"]
        else:
            with Image.open(img) as im:
                W, H = im.size
        objs, _ = validate(rec.get("objects", []))
        objs, pf = postfilter(objs, img)
        if VERSION == "v3":
            objs, pf3 = postfilter_v3(objs, stem, mi, W, H)
            pf = pf + pf3
        lines, cnt, drop = yolo_lines(objs, W, H)
        items.append({"stem": stem, "img": img, "lines": lines, "cls": cnt, "drop": drop, "pf": len(pf),
                      "group": group_of(stem, mi), "manifest_split": (mi or {}).get("split"), "dev": (mi or {}).get("dev")})
    if not items:
        sys.exit("labels_raw 沒有可用的標註（先跑 label）")
    groups: Dict[str, Dict[str, Any]] = {}
    for it in items:
        g = groups.setdefault(it["group"], {"n": 0, "cls": Counter()})
        g["n"] += 1
        g["cls"].update(it["cls"])
    if VERSION == "v3" and args.resplit:
        sys.exit("v3 不能 --resplit：split 以 manifest 為準（保留房間一定要在 val）")
    use_manifest = VERSION in ("v2", "v3") and not args.resplit
    if use_manifest:
        miss = [it["stem"] for it in items if it["manifest_split"] not in ("train", "val")]
        if miss:
            sys.exit(f"manifest 沒有這些圖的 split：{miss[:5]}")
        val = {it["group"] for it in items if it["manifest_split"] == "val"}
        clash = {it["group"] for it in items if it["manifest_split"] == "train"} & val
        if clash:
            sys.exit(f"同一個 split_group 同時在 train 和 val（洩漏）：{sorted(clash)[:5]}")
        if VERSION == "v3":
            if not os.path.exists(HOLDOUT_V3):
                sys.exit("找不到 ml_work/dataset_v3/holdout_groups.json（v3 一定要有保留房間清單）")
            with open(HOLDOUT_V3, encoding="utf-8") as fh:
                hold = set(json.load(fh)["groups"])
            bad = sorted(it["stem"] for it in items if it["group"] in hold and it["manifest_split"] != "val")
            if bad:
                sys.exit(f"保留房間的圖不在 val（洩漏）：{bad[:5]}")
        warns = []
        n_unl = len(meta["images"]) - len(items)
        if n_unl:
            warns.append(f"manifest 有 {len(meta['images'])} 張，只有 {len(items)} 張有標註快取（{n_unl} 張還沒標，不會進資料集）")
    else:
        val, warns = split_groups(groups, args.val, args.seed)

    for sub in ("images", "labels"):
        p = os.path.join(DS_DIR, sub)
        if os.path.isdir(p):
            shutil.rmtree(p)
        for sp in ("train", "val"):
            os.makedirs(os.path.join(p, sp), exist_ok=True)
    stat = {"train": Counter(), "val": Counter()}
    nimg = Counter()
    empty = Counter()
    dropped = 0
    pf_total = sum(it["pf"] for it in items)
    split_rec = {}
    for it in items:
        sp = "val" if it["group"] in val else "train"
        shutil.copyfile(it["img"], os.path.join(DS_DIR, "images", sp, it["stem"] + ".jpg"))
        with open(os.path.join(DS_DIR, "labels", sp, it["stem"] + ".txt"), "w") as fh:
            fh.write("\n".join(it["lines"]) + ("\n" if it["lines"] else ""))
        stat[sp].update(it["cls"])
        nimg[sp] += 1
        empty[sp] += 0 if it["lines"] else 1
        dropped += it["drop"]
        split_rec[it["stem"]] = {"split": sp, "group": it["group"], **({"dev": it["dev"]} if it.get("dev") else {})}
    names = "\n".join(f"  {i}: {n}" for i, n in enumerate(CLASSES))
    with open(os.path.join(DS_DIR, "data.yaml"), "w", encoding="utf-8") as fh:
        fh.write(f'path: "{DS_DIR}"\ntrain: images/train\nval: images/val\nnc: {len(CLASSES)}\nnames:\n{names}\n')
    atomic_json(os.path.join(DS_DIR, "split.json"), {"val_frac": args.val, "seed": args.seed,
                                                    "val_groups": sorted(val), "images": split_rec,
                                                    **({"source": "manifest" if use_manifest else "class_aware"} if VERSION in ("v2", "v3") else {})})
    print(f"圖：train {nimg['train']}　val {nimg['val']}（{nimg['val'] / max(1, len(items)):.1%}）"
          f"　group：train {len(groups) - len(val)}　val {len(val)}　空標註圖 train {empty['train']} / val {empty['val']}"
          f"　丟掉退化框 {dropped}　後處理丟掉 {pf_total}" + (f"　壞快取檔 {bad_files}" if bad_files else ""))
    print(f"{'類別':<12}{'train':>7}{'val':>7}")
    for i, n in enumerate(CLASSES):
        print(f"{i} {n:<10}{stat['train'][i]:>7}{stat['val'][i]:>7}")
    for w in warns:
        print("!!", w)
    if not nimg["val"]:
        print("!! val 是空的（標註圖太少或只有一個 group），訓練前要先多標一些")
    print(f"輸出：{DS_DIR}/data.yaml")


# ---------------- audit ----------------
COLORS_V1 = {"boss": (255, 40, 40), "enemy": (255, 150, 0), "weakpoint": (255, 255, 0), "move_panel": (0, 200, 255),
          "warp": (200, 60, 255), "block": (160, 160, 160), "mine": (255, 0, 150), "gravity": (0, 255, 90)}


COLORS = COLORS_V1


def font(size: int) -> Any:
    from PIL import ImageFont
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def cmd_audit(args: Any) -> None:
    from PIL import Image, ImageDraw
    meta = load_meta()
    by_stem_meta = {i["stem"]: i for i in meta["images"]}
    have = {f[:-5] for f in os.listdir(RAW_DIR) if f.endswith(".json") and not f.endswith(".tmp")} if os.path.isdir(RAW_DIR) else set()
    stems = select([i["stem"] for i in meta["images"] if i["stem"] in have], args)
    stems = [s for s in stems if s in have]
    if args.limit:
        stems = stems[:args.limit]
    if not stems:
        sys.exit("沒有已標註的圖可畫（先跑 label）")
    tw = args.tile_width
    tiles = []
    f_box, f_title = font(14), font(13)
    for s in stems:
        im = Image.open(os.path.join(IMG_DIR, s + ".jpg")).convert("RGB")
        W, H = im.size
        with open(os.path.join(RAW_DIR, s + ".json"), encoding="utf-8") as fh:
            rec = json.load(fh)
        objs, bad = validate(rec.get("objects", []))
        objs, pf = postfilter(objs, os.path.join(IMG_DIR, s + ".jpg"))
        if VERSION == "v3":
            objs, pf3 = postfilter_v3(objs, s, by_stem_meta.get(s), W, H)
            pf = pf + pf3
        k = tw / W
        im = im.resize((tw, round(H * k)), Image.LANCZOS)
        dr = ImageDraw.Draw(im)
        for o in pf:                                   # 後處理丟掉的：灰框＋「x」，看得到丟了什麼
            y0, x0, y1, x1 = o["box_2d"]
            box = (x0 / 1000 * tw, y0 / 1000 * im.height, x1 / 1000 * tw, y1 / 1000 * im.height)
            dr.rectangle(box, outline=(110, 110, 110), width=1)
            dr.text((box[0] + 2, box[1] + 1), "x " + o["label"], fill=(150, 150, 150), font=f_box)
        for o in objs:
            y0, x0, y1, x1 = o["box_2d"]
            box = (x0 / 1000 * tw, y0 / 1000 * im.height, x1 / 1000 * tw, y1 / 1000 * im.height)
            col = COLORS[o["label"]]
            dr.rectangle(box, outline=col, width=2)
            tx, ty = box[0] + 1, max(0, box[1] - 15)
            dr.rectangle((tx - 1, ty, tx + 7 * len(o["label"]) + 4, ty + 15), fill=(0, 0, 0))
            dr.text((tx + 1, ty), o["label"], fill=col, font=f_box)
        cnt = Counter(o["label"] for o in objs)
        title = (s + "\n" + " ".join(f"{k2}:{v}" for k2, v in sorted(cnt.items())) + (f" invalid:{bad}" if bad else "")
                 + (f" 後處理丟:{len(pf)}" if pf else ""))
        tiles.append((im, title))
    cols = max(1, min(args.cols, len(tiles)))
    th = max(t[0].height for t in tiles) + 34
    rows = (len(tiles) + cols - 1) // cols
    pos, x, y = [], 6, 6
    for i, n in enumerate(CLASSES):                 # 圖例放不下一排就換行
        wd = 22 + 9 * len(f"{i} {n}")
        if x + wd > cols * tw and x > 6:
            x, y = 6, y + 20
        pos.append((x, y, i, n))
        x += wd
    legend_h = y + 22
    S = Image.new("RGB", (cols * tw, legend_h + rows * th), (20, 20, 20))
    dr = ImageDraw.Draw(S)
    for x, y, i, n in pos:
        dr.rectangle((x, y, x + 14, y + 14), fill=COLORS[n])
        dr.text((x + 18, y), f"{i} {n}", fill=(255, 255, 255), font=f_box)
    for i, (im, title) in enumerate(tiles):
        x0, y0 = (i % cols) * tw, legend_h + (i // cols) * th
        S.paste(im, (x0, y0))
        dr.multiline_text((x0 + 3, y0 + im.height + 1), title, fill=(255, 255, 0), font=f_title, spacing=2)
    out = args.out or os.path.join(WORK, {"v2": "audit_pilot_v2.jpg", "v3": "audit_pilot_v3.jpg"}.get(VERSION, "audit_pilot.jpg"))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    S.save(out, quality=88)
    print(f"{len(tiles)} 張 → {out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--version", choices=["v1", "v2", "v3"], default="v1",
                        help="v2＝11 類（ml_work/dataset_v2、labels_raw_v2）；v3＝12 類（dataset_v3、labels_raw_v3）；預設 v1")
    common.add_argument("--pilot", action="store_true", help="v2／v3：只處理該版 pilot.json 的先導子集")
    p = sub.add_parser("label", help="呼叫 Gemini 標註（花錢）", parents=[common])
    p.add_argument("--dry-run", action="store_true", help="只列出會送哪些圖，不呼叫 API（不需要金鑰）")
    p.add_argument("--limit", type=int, default=0, help="這次最多送幾張（扣掉已快取的之後）")
    p.add_argument("--stems", help="逗號分隔的 stem")
    p.add_argument("--match", help="stem 的 regex")
    p.add_argument("--force", action="store_true", help="已有快取也重標")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--model", help=f"預設 .env 的 GEMINI_VISION_MODEL，再沒有就 {DEFAULT_MODEL}")
    p.add_argument("--thinking-budget", type=int, default=0, help="2.5 flash 用 0 關掉 thinking 省錢；-1＝不設定（模型預設）")
    p.add_argument("--thinking-level", help="minimal/low/medium/high/none；不給時 gemini-2.x 送 thinking_budget，其他模型 v1 用 minimal、v2 用 low")
    p.add_argument("--temperature", type=float, default=0.2)
    p.add_argument("--media-resolution", choices=["low", "medium", "high"], help="不給就用模型預設")
    p.add_argument("--retries", type=int, default=6)
    p.add_argument("--timeout", type=int, default=120, help="每次請求逾時秒數")
    p.set_defaults(fn=cmd_label)
    p = sub.add_parser("convert", help="labels_raw → YOLO 資料集＋group split", parents=[common])
    p.add_argument("--resplit", action="store_true", help="v2：不用 manifest 的 split，改用類別感知的貪婪切法")
    p.add_argument("--val", type=float, default=0.15)
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(fn=cmd_convert)
    p = sub.add_parser("audit", help="把框畫回原圖", parents=[common])
    p.add_argument("--out")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--stems")
    p.add_argument("--match")
    p.add_argument("--cols", type=int, default=5)
    p.add_argument("--tile-width", type=int, default=375)
    p.set_defaults(fn=cmd_audit)
    args = ap.parse_args()
    apply_version(args.version)
    try:
        args.fn(args)
    except KeyboardInterrupt:
        sys.exit(130)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001     例外訊息也先遮金鑰
        print(f"錯誤：{type(e).__name__}: {mask(e)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
