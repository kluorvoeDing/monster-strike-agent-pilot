"""
把 console.html（正式版）轉成 console_v3.html（第三版介面，2026-11-11 定案的示意）。
過渡用：v3 驗證完、換成正式版之後，這支和舊的 console.html 就可以刪掉。

  python3 tools/build_console_v3.py
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
s = open(os.path.join(ROOT, "console_v2_backup.html"), encoding="utf-8").read()   # 已換上正式版（2026-11-11）：來源改讀備份


def rep(old, new, count=1):
    global s
    assert old in s, "找不到：" + old[:70]
    s = s.replace(old, new, count)


def cut(start, end, new, keep_end=True):
    """把 start（含）到 end（不含）換成 new。"""
    global s
    a = s.index(start)
    b = s.index(end, a + len(start))
    s = s[:a] + new + (s[b:] if keep_end else s[b + len(end):])


# ============================ CSS：玻璃質感、明暗、版面 ============================
CSS = r'''
  /* ===== 第三版（2026-11-11）：霧面玻璃、明暗兩套、格線切齊 ===== */
  :root {
    --bg: #12161C; --card: rgba(255,255,255,.055); --line: rgba(255,255,255,.13); --text: #E4E8EE; --muted: #8D97A6; --faint: #566070;
    --ink: #F4F6F9; --accent: #F4B63A; --on-accent: #1A1404; --soft: rgba(255,255,255,.07); --hi: rgba(255,255,255,.10);
    --red-bg: #3A1F22; --red: #F0736D; --green-bg: #17322A; --green: #4FCB86;
    --yellow-bg: #3A2F12; --yellow: #F4B63A; --blue-bg: #17283F; --blue: #5AA2FF;
    --g1: rgba(244,182,58,.26); --g2: rgba(90,162,255,.30); --g3: rgba(64,200,170,.18); --base: #0C1016;
    --shadow: rgba(0,0,0,.35); --solid: #1B212A;
    --mono: 'Chakra Petch', ui-monospace, 'SF Mono', Menlo, monospace;
    --screen-h: min(calc(100dvh - 250px), 900px);
    color-scheme: dark;
  }
  :root[data-ui="light"] {
    --bg: #EEF0F3; --card: rgba(255,255,255,.55); --line: rgba(255,255,255,.9); --text: #232A33; --muted: #5E6875; --faint: #A3ACB8;
    --ink: #0E1318; --accent: #9A6700; --on-accent: #FFFFFF; --soft: rgba(20,30,45,.06); --hi: rgba(255,255,255,.9);
    --red-bg: #FDEBEC; --red: #A4302E; --green-bg: #E3F2E6; --green: #2F7D3B;
    --yellow-bg: #FBF1D3; --yellow: #8A5D00; --blue-bg: #E3EFFD; --blue: #2F6FED;
    --g1: rgba(244,182,58,.45); --g2: rgba(90,162,255,.40); --g3: rgba(64,200,170,.30); --base: #E4E9F0;
    --shadow: rgba(20,30,45,.12); --solid: #FFFFFF;
    color-scheme: light;
  }
  html, body { background: var(--base); }
  body { background: radial-gradient(55% 45% at 12% 0%, var(--g1), transparent 70%), radial-gradient(50% 50% at 92% 18%, var(--g2), transparent 70%),
    radial-gradient(60% 50% at 50% 100%, var(--g3), transparent 70%), var(--base); }
  body.has-alert { --screen-h: min(calc(100dvh - 300px), 900px); }
  body.log-open { --screen-h: min(calc(100dvh - 250px - min(34vh, 320px)), 900px); }
  body.has-alert.log-open { --screen-h: min(calc(100dvh - 300px - min(34vh, 320px)), 900px); }
  header { background: none; border-color: var(--line); }
  .card, .bd-dev, .hud, .logdock, .stage-dialog { -webkit-backdrop-filter: blur(18px) saturate(1.4); backdrop-filter: blur(18px) saturate(1.4); box-shadow: inset 0 1px 0 var(--hi), 0 6px 20px var(--shadow); }
  .card { padding: 14px 16px; }
  .stage-dialog { background: var(--solid); }
  select.stage, .lib-sels select, .stage-fields input, .stage-fields select, .stage-fields textarea, .co-controls input[type=number], .co-controls textarea { background-color: var(--card); color: var(--text); }
  select option, select optgroup { background: var(--solid); color: var(--text); }
  .pill { background: var(--soft); }
  .btn:hover:not(:disabled) { background: var(--soft); }
  .btn.primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 650; }
  .btn.primary:hover:not(:disabled) { background: var(--accent); filter: brightness(1.08); }
  .btn.danger { background: var(--red-bg); border-color: var(--red); color: var(--red); }
  .btn.danger:hover:not(:disabled) { background: var(--red-bg); filter: brightness(1.12); }
  .seg button.on { background: var(--soft); color: var(--accent); font-weight: 650; }
  .tabs { align-items: center; border-color: var(--line); }
  .tabs button.on { border-color: var(--accent); }
  .tabs .mode-seg { margin-left: 18px; }
  .tabs .mode-seg button { border-bottom: 0; margin: 0; padding: 0 12px; }
  .mode-note { margin-left: 10px; font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .screen, .co-board { background: #090B0E; border-color: var(--line); }
  .bar, .bd-bar { background: var(--soft); }
  .bar i { background: var(--accent); }
  .bd-acc::before { background: var(--faint); }
  .bd-shot:has(img[hidden]) { background: #090B0E; }
  .pick button:hover, .route:hover, .route.on { background: var(--soft); border-color: var(--accent); }
  .pick .chip { background: var(--soft); }
  .aim:hover { background: var(--soft); }
  .switch i { background: var(--soft); }
  .switch i::after { background: var(--muted); box-shadow: none; }
  .switch input:checked + i { background: var(--accent); }
  .switch input:checked + i::after { background: var(--on-accent); }
  input[type=range]::-webkit-slider-thumb { border-color: var(--accent); background: var(--solid); }
  .chip.on { background: var(--yellow-bg); border-color: var(--accent); color: var(--accent); font-weight: 600; }
  .step .n { background: var(--soft); }
  .step.now .n { background: var(--yellow-bg); color: var(--accent); }
  .toast { background: var(--solid); color: var(--text); border: 1px solid var(--line); box-shadow: 0 8px 24px var(--shadow); }
  .face { background-color: var(--soft); }
  ::selection { background: var(--yellow-bg); color: var(--ink); }
  .i-tip { display: inline-grid; place-items: center; width: 15px; height: 15px; border-radius: 50%; border: 1px solid var(--faint); color: var(--muted); font: 600 10px var(--sans); cursor: help; flex: none; }
  .row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; min-width: 0; }
  .row .end { margin-left: auto; }
  .card h3 { margin-bottom: 0; }
  #stageNoteText { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  .card { display: grid; gap: 10px; align-content: start; min-width: 0; }
  dialog.card:not([open]), .card[hidden], .card.pick:not(.show) { display: none; }
  .card.pick.show { display: flex; }

  /* 版面：左邊手機畫面，右邊依模式換面板；所有欄位上下切齊 */
  main { gap: 12px; padding: 12px 20px; }
  .viewer { gap: 8px; }
  .vstack { display: flex; flex-direction: column; gap: 8px; min-height: 0; }
  .side { overflow-y: auto; scrollbar-width: thin; display: grid; gap: 12px; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr); align-content: stretch; }
  .side > .pick { grid-column: 1 / -1; }
  .pane { flex: none; overflow: visible; padding: 0; display: flex; flex-direction: column; gap: 12px; min-width: 0; min-height: 0; }
  .pane[hidden] { display: none; }
  .pane > .card:last-child, .pane > #knobGroups:last-child > .card:last-child { flex: 1; }
  #knobGroups { display: flex; flex-direction: column; gap: 12px; }
  #knobGroups:empty { display: none; }
  #pane-run { grid-column: 1 / -1; }
  .side[data-view=run].no-set #pane-team { grid-column: 1 / -1; }
  .side[data-view=run].no-set #pane-settings { display: none; }
  .side[data-view=assist], .side[data-view=cooperate] { grid-template-rows: minmax(0, 1fr); }
  #pane-assist, #pane-cooperate { display: contents; }
  #pane-assist[hidden], #pane-cooperate[hidden] { display: none; }
  .col { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
  .col > .card:last-child { flex: 1; }
  .side[data-view=bond] { display: block; }
  @media (max-width: 900px) { .side { grid-template-columns: minmax(0, 1fr); grid-template-rows: none; } #pane-run, .side > .pick { grid-column: auto; } }

  /* 自動：進度環、場次軌道 */
  .hero { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 18px; align-items: center; }
  .ring { position: relative; width: 124px; height: 124px; flex: none; }
  .ring svg { width: 100%; height: 100%; transform: rotate(-90deg); }
  .ring circle { fill: none; stroke-width: 9; stroke: var(--soft); }
  .ring #ringArc { stroke: var(--accent); stroke-linecap: round; transition: stroke-dasharray .4s; }
  .ring .v { position: absolute; inset: 0; display: grid; place-content: center; text-align: center; }
  .ring .v b { font: 700 38px/1 var(--mono); color: var(--ink); }
  .ring .v span { font: 600 12px var(--mono); color: var(--muted); letter-spacing: .06em; }
  .turn { display: grid; gap: 9px; min-width: 0; }
  .turn .big { font: 700 14px var(--mono); letter-spacing: .12em; color: var(--accent); }
  .turn .sub { font-size: 13px; color: var(--muted); }
  .duo { color: var(--faint); }
  .duo .face { width: 40px; height: 40px; border-radius: 50%; border: 2px solid var(--ink); }
  .duo .face.tgt { border-color: var(--blue); outline: 0; }
  .track { display: grid; gap: 4px; }
  .track i { height: 20px; border-radius: 4px; background: var(--soft); }
  .track i.ok { background: var(--green); } .track i.ng { background: var(--red); }
  .track i.now { background: none; border: 2px solid var(--accent); }
  .stats { gap: 0; }
  .stat { padding: 2px 12px; border-left: 1px solid var(--line); min-width: 0; }
  .stat:first-child { border-left: 0; padding-left: 0; }
  .stat .v { font: 700 20px/1.3 var(--mono); color: var(--ink); letter-spacing: 0; }
  .stats-foot { margin: 0; } .stats-foot:empty { display: none; }

  /* 隊伍：四顆球，點頭像設為優先目標 */
  #team { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  .member { display: grid; grid-template-columns: 1fr; justify-items: center; gap: 6px; padding: 0; }
  .member + .member { border-top: 0; }
  .member .face { width: 56px; height: 56px; border-radius: 50%; border: 2px solid var(--line); position: relative; cursor: pointer; }
  .member .face:disabled { cursor: default; }
  .member .face i { position: absolute; right: -6px; bottom: -3px; font: 700 10px/1 var(--mono); font-style: normal; background: var(--accent); color: var(--on-accent); padding: 2px 4px; border-radius: 5px; }
  .member.prio .face { border-color: var(--accent); box-shadow: 0 0 0 3px var(--yellow-bg); }
  .member.firing .face { outline: 2px solid var(--blue); outline-offset: 2px; }
  .member input { width: 100%; text-align: center; border: 0; border-bottom: 1px dashed transparent; background: transparent; font-size: 12.5px; padding: 0; outline: none; }
  .member input:hover, .member input:focus { border-color: var(--faint); }
  .gauge-row { display: flex; align-items: center; gap: 10px; }
  .gauge-row input[type=range] { flex: 1; margin: 0; }
  .gauge-row .big { font: 700 14px var(--mono); color: var(--ink); white-space: nowrap; }
  .togs { display: grid; grid-template-columns: repeat(auto-fit, minmax(84px, 1fr)); gap: 8px; }
  .togs:empty { display: none; }
  .tog { display: flex; align-items: center; justify-content: center; gap: 6px; padding: 9px 6px; border-radius: 10px; border: 1px solid var(--line); color: var(--muted); font-size: 13px; white-space: nowrap; }
  .tog::before { content: ''; width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
  .tog.on { border-color: var(--accent); background: var(--yellow-bg); color: var(--accent); font-weight: 600; }
  .lib-sub { margin: 0; font-size: 12px; font-weight: 600; color: var(--muted); display: flex; align-items: center; gap: 6px; }
  .chips { margin: 0; }
  .lib-sels { grid-template-columns: 1fr; }
  .sw-row, .knob { padding: 0; }
  .sw-row + .sw-row, .knob + .sw-row, .sw-row + .knob, .knob + .knob, .kv + .knob { border-top: 0; }

  /* 看路線／代打 */
  .angle-big { font: 700 28px/1.1 var(--mono); color: var(--ink); }
  #routes { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  #routes .empty { grid-column: 1 / -1; }
  .route { display: grid; grid-template-columns: 1fr; gap: 5px; padding: 8px; text-align: left; }
  .route + .route { margin-top: 0; }
  #routesCard { grid-template-rows: auto minmax(0, 1fr); }
  #routes { grid-auto-rows: minmax(120px, 1fr); min-height: 0; }
  .route { grid-template-rows: minmax(0, 1fr) auto auto; min-height: 0; }
  .route svg { width: 100%; height: 100%; min-height: 0; background: #090B0E; border-radius: 6px; display: block; }
  .route b { font: 700 15px/1 var(--mono); color: var(--ink); }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 14px; font-size: 12px; color: var(--muted); }
  .legend span::before { content: ''; display: inline-block; width: 10px; height: 10px; border-radius: 50%; border: 2px solid var(--c); margin-right: 5px; vertical-align: -1px; }
  .co-controls .btn, .co-controls .chip { min-height: 36px; }
  .co-controls { gap: 10px; }
  #coTags .chip:has(input:checked) { background: var(--yellow-bg); border-color: var(--accent); color: var(--accent); font-weight: 600; }
  #coTags input { display: none; }
  #coBoardWrap .co-board { flex: none; }

  /* 每日：三個任務並排 */
  .tasks { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); margin-bottom: 12px; }
  .tasks .card[hidden] { display: none; }
  .task-opts { display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; min-height: 30px; }
  .task-foot { display: flex; align-items: center; gap: 8px; }
  .task-foot p { margin: 0; flex: 1; min-width: 0; font-size: 12.5px; color: var(--text); font-variant-numeric: tabular-nums; }
  .task-foot .off { color: var(--muted); }
  .task-msg { font-size: 12px; color: var(--muted); min-height: 0; }
  .task-msg:empty { display: none; }
  .bd-devs { margin-bottom: 12px; }
  .bd-title b { color: var(--ink); }
  .bd-acc { background: var(--card); }
  .bd-acc.cur { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
  .bd-acc.cur::before { background: var(--accent); box-shadow: 0 0 0 3px var(--yellow-bg); }
  .logbar .dbg { display: inline-flex; align-items: center; gap: 8px; flex: none; }
  .logbar-wrap { display: flex; align-items: center; }
  .logbar-wrap .logbar { flex: 1; min-width: 0; }
  .logbar-wrap .dbg { padding-right: 20px; font-size: 12px; color: var(--muted); display: inline-flex; align-items: center; gap: 8px; flex: none; }
  .logbar-wrap .dbg[hidden] { display: none; }
</style>'''
rep("</style>", CSS)
rep('<title>MS Pilot 指揮艙</title>', '<title>MS Pilot 指揮艙</title>\n<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&display=swap">')

# ============================ 頁首與分頁 ============================
rep('''  <span class="grow"></span>
  <span class="farm-only" style="display:contents">''', '''  <span class="grow"></span>
  <button class="btn sm" id="themeBtn" type="button" onclick="toggleUi()" title="切換明暗"></button>
  <span class="farm-only" style="display:contents">''')
cut('<nav class="tabs" id="tabs" aria-label="分頁">', '<div class="alert" id="alert">', '''<nav class="tabs" id="tabs" aria-label="分頁">
  <button data-page="battle" class="on">戰鬥</button>
  <button data-page="daily">每日</button>
  <span class="seg mode-seg" id="modeSeg" title="誰決定角度、誰出手">
    <button data-m="run">自動</button><button data-m="assist">看路線</button><button data-m="cooperate">代打</button>
  </span>
  <span class="mode-note" id="modeNote"></span>
</nav>
''')

# ============================ 左邊：手機畫面 ============================
cut('  <section class="viewer">', '  <!-- ======== 右：操作面板 ======== -->', '''  <section class="viewer">
    <div class="vstack" id="viewerLive">
      <div class="viewer-bar">
        <span class="seg" id="srcSeg">
          <button id="srcLive" onclick="setSrc('live')"><i class="dot" id="srcDot"></i>即時</button>
          <button id="srcBoard" onclick="setSrc('board')">決策</button>
        </span>
        <span class="seg" id="layerSeg" title="畫面上的標示">
          <button id="layerAim" class="on" onclick="toggleLayer('aim')">瞄準線</button>
          <button id="layerHole" class="on" onclick="toggleLayer('hole')">黑洞</button>
        </span>
      </div>
      <div class="screen" id="screen"><canvas id="cv" width="552" height="1200"></canvas><span class="badge" id="badge"></span></div>
      <div class="viewer-bar" id="toolBar" hidden>
        <span class="seg"><button id="toolBall" onclick="setTool('ball')">選球</button><button id="toolAim" onclick="setTool('aim')">方向</button><button id="toolTgt" onclick="setTool('tgt')">目標</button></span>
        <button class="btn sm" onclick="assistReset()" title="Esc">清除</button>
      </div>
      <div class="hud" id="hud"><span>角度 <b id="hudAngle">—</b></span><span id="hudPath">—</span></div>
    </div>
    <div class="vstack" id="coBoardWrap" hidden>
      <div class="co-board">
        <img id="coFrame" alt="代打盤面截圖" hidden>
        <canvas id="coCanvas" width="552" height="1200" aria-label="點擊設定方向；可切換為改球位置"></canvas>
        <span class="badge" id="coFrameNote">尚無盤面截圖</span>
      </div>
      <div class="viewer-bar">
        <button class="btn sm" id="coMoveBall" aria-pressed="false" onclick="coToggleBall()">改球位置</button>
        <span class="note" id="coClickHelp">點盤面設定方向</span>
      </div>
    </div>
  </section>

''')

# ============================ 右邊：面板 ============================
SIDE = r'''  <section class="side" data-view="run">
    <div class="card pick" id="pick"><div class="ph"><b>選一條路線</b><span id="pickLeft"></span></div><div id="pickList"></div></div>

    <!-- 自動：進度 -->
    <div class="pane" id="pane-run">
      <div class="card">
        <div class="hero">
          <div class="ring"><svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="52"/><circle id="ringArc" cx="60" cy="60" r="52" stroke-dasharray="0 327"/></svg>
            <div class="v"><b id="ringNum">—</b><span id="ringTot">/ — 場</span></div></div>
          <div class="turn">
            <div class="row"><span class="big" id="nowBig">待機中</span><small class="muted end" id="statsSrc"></small></div>
            <div class="row"><div class="duo" id="duo" hidden><div class="face" id="fShooter" title="發射"></div>→<div class="face tgt" id="fTarget" title="目標"></div></div><span class="sub" id="nowSub">沒有在刷關</span></div>
            <div class="track" id="track" title="每一格是一場：綠＝通關、紅＝失敗、框＝進行中"></div>
          </div>
        </div>
        <div class="stats">
          <div class="stat"><div class="k">通關</div><div class="v" id="sClear">—</div></div>
          <div class="stat"><div class="k">平均時間</div><div class="v" id="sTime">—</div></div>
          <div class="stat"><div class="k">平均回合</div><div class="v" id="sTurns">—</div></div>
          <div class="stat"><div class="k">運氣</div><div class="v" id="sLuck">—</div><div class="bar"><i id="luckBar"></i></div></div>
        </div>
        <div class="stats-foot" id="sFine"></div>
      </div>
    </div>

    <!-- 自動：隊伍與常用開關 -->
    <div class="pane" id="pane-team" hidden>
      <div class="card">
        <h3><span>隊伍 <span class="i-tip" title="頭像從戰鬥畫面最下方的隊伍列裁切，每場自動更新。出擊的是遊戲裡上次使用的隊伍。點頭像設為優先目標。">i</span></span><button class="btn sm" onclick="refreshAvatars()"><svg class="i"><use href="#i-refresh"/></svg>重讀頭像</button></h3>
        <div id="team"></div>
        <div id="gaugeCard">
          <div class="gauge-row"><span>聚能時間</span><input type="range" id="gaugeRange" min="100" max="900" step="10"><span class="big" id="gaugeBig">440 ms</span></div>
          <input id="gaugeIn" type="number" hidden>
          <div class="note" id="gaugeNote" hidden></div>
          <details id="perSlot"><summary>個別微調</summary><div class="slots" id="slotGrid"></div></details>
        </div>
        <div class="togs" id="quickTogs"></div>
      </div>
    </div>

    <!-- 自動：這一關的設定 -->
    <div class="pane" id="pane-settings" hidden>
      <div class="card" id="libCard" hidden>
        <div class="lib-sels" id="libSels"></div>
        <div class="lib-warn" id="libModeWarn" hidden></div>
        <div class="lib-sub">只打有這些陷阱的關 <span class="i-tip" title="選多個＝同時有這些陷阱的關卡。都不選＝不限陷阱。">i</span></div>
        <div class="chips" id="libFilter"></div>
        <div class="lib-sub">隊伍能應付的陷阱 <span class="i-tip" title="出擊前會讀關卡的陷阱詳情，有清單外的陷阱就跳過那一關。換陷阱前，請先在遊戲裡換好對應能力的角色。">i</span></div>
        <div class="chips" id="libAllow"></div>
        <label class="sw-row"><span>出擊前檢查陷阱</span><span class="switch"><input type="checkbox" id="libCheck"><i></i></span></label>
      </div>
      <div class="card" id="semiCard" hidden>
        <div class="kv"><span>每一發的路線</span>
          <span class="seg"><button id="modeAuto" onclick="setMode('auto')">自動</button><button id="modeSemi" onclick="setMode('semi')">半自動</button></span></div>
      </div>
      <div id="knobGroups"></div>
      <div class="card" id="stageNote" hidden><h3>關卡備註</h3><div class="note" id="stageNoteText"></div></div>
    </div>

    <!-- 看路線 -->
    <div class="pane" id="pane-assist" hidden>
      <div class="col">
        <div class="card">
          <div class="row"><span class="angle-big" id="aAngle">—</span><span class="note" id="aPath"></span>
            <button class="btn sm end" onclick="aNudge(-0.5)">−0.5</button><button class="btn sm" onclick="aNudge(0.5)">＋0.5</button></div>
          <div class="note" id="assistSrc"></div>
        </div>
        <div class="card">
          <h3>路線計算</h3>
          <div class="knob"><div class="hd"><span>反彈次數</span><output id="bncOut">3</output></div><input type="range" id="bncRange" min="1" max="8" step="1" value="3"></div>
          <div class="knob" id="hitRow"><div class="hd"><span>命中範圍</span><output id="hitOut">40 px</output></div><input type="range" id="hitRange" min="20" max="80" step="2" value="40"></div>
          <label class="sw-row"><span>偵測黑洞與黃方塊</span><span class="switch"><input type="checkbox" id="detOn" checked><i></i></span></label>
          <div class="note" id="detNote"></div>
        </div>
        <div class="card">
          <h3>怎麼用</h3>
          <div class="step" id="st1"><span class="n">1</span><span>點「選球」，在畫面上點你這回合要打的球</span></div>
          <div class="step" id="st2"><span class="n">2</span><span>移動滑鼠看反彈路線，點一下固定方向</span></div>
          <div class="step" id="st3"><span class="n">3</span><span>點「目標」再點想撞到的位置，右邊列出打得到的路線</span></div>
          <div class="legend"><span style="--c:#fff">你的球</span><span style="--c:#7CC4F5">目標</span><span style="--c:#FF4D4F">黑洞</span></div>
        </div>
      </div>
      <div class="col">
        <div class="card" id="routesCard">
          <h3><span>打得到目標的路線</span><small id="routesInfo"></small></h3>
          <div id="routes"></div>
        </div>
      </div>
    </div>

    <!-- 代打 -->
    <div class="pane" id="pane-cooperate" hidden>
      <div class="col">
        <div class="card">
          <h3><span>代打 <span class="i-tip" title="腳本每回合提出角度，你確認或修改後由 Mac 出手；每一發都會記錄角度、理由與畫面。目前只支援追憶書庫黎絕關卡。">i</span></span><span id="coStatus" class="pill">待機</span></h3>
          <div class="row"><button class="btn primary sm" id="coRun" onclick="coRunToggle()">啟動代打</button><label class="bd-once"><input type="checkbox" id="coInBattle"> 已在戰鬥中</label></div>
          <p id="coStats" class="note">等待代打狀態</p>
          <p id="coReason" class="note">等待腳本提出建議</p>
          <p id="coUncertain" class="co-warning" hidden><b>無把握</b>，請確認盤面後再出手。</p>
        </div>
        <div class="card co-controls">
          <h3><span>角度 <span class="i-tip" title="0° 向右、90° 向上。白圈：球；黃點：光子；藍虛線：腳本提案；橘線：你選的方向（只預覽牆面反彈）。">i</span></span></h3>
          <div class="co-angle">
            <button class="btn" id="coMinus" aria-label="角度減少零點五度" onclick="coStep(-0.5)">−0.5°</button>
            <input id="coDeg" type="number" step="0.5" aria-label="方向角度" oninput="coSetDeg(this.value)">
            <button class="btn" id="coPlus" aria-label="角度增加零點五度" onclick="coStep(0.5)">＋0.5°</button>
          </div>
          <label class="sw-row"><span>使用大招</span><span class="switch"><input id="coSS" type="checkbox"><i></i></span></label>
        </div>
      </div>
      <div class="col">
        <div class="card co-controls">
          <div id="coShot" class="co-controls">
            <h3>出手理由（必選）</h3>
            <div class="chips" id="coTags"></div>
            <textarea id="coNote" rows="2" placeholder="備註（選填）" aria-label="備註"></textarea>
            <div class="row">
              <button class="btn primary" id="coFire" onclick="coSend('fire')" disabled>出手</button>
              <button class="btn" id="coManual" onclick="coSend('skip_manual')" disabled>我手動打了</button>
              <button class="btn danger end" id="coStop" onclick="coSend('stop')" disabled>停止</button>
            </div>
          </div>
          <div id="coDefeat" class="co-controls" hidden>
            <p class="co-warning">全滅，請選擇吃奇蹟罐或撤退。</p>
            <button class="btn primary" id="coRevive" onclick="coSend('revive')" disabled>吃奇蹟罐</button>
            <button class="btn danger" id="coRetreat" onclick="coSend('retreat')" disabled>撤退</button>
          </div>
          <p id="coResult" role="status" aria-live="polite"></p>
        </div>
      </div>
    </div>

    <!-- 每日 -->
    <div class="pane stack" id="pane-bond" hidden>
      <div class="tasks">
        <div class="card">
          <div class="row"><div class="bd-title"><b>刷羈絆</b></div><small class="muted">時之間 壹 · 222</small><span id="bdPill" class="pill end">待機</span></div>
          <div class="task-opts">
            <span class="seg" id="bdMode"><button data-mode="semi" onclick="bdMode('semi')">半自動</button><button data-mode="auto" onclick="bdMode('auto')">全自動</button></span>
            <label class="bd-once"><input type="checkbox" id="bdOnce"> 只跑 1 個</label>
          </div>
          <div class="task-foot"><p id="bdCountMini"></p>
            <button class="btn primary sm" id="bdStart" onclick="bdStart()"><svg class="i"><use href="#i-play"/></svg>開始</button>
            <button class="btn sm" id="bdPause" onclick="bdPause()">暫停</button>
            <button class="btn danger sm" id="bdStop" onclick="bdStop()">停止</button></div>
          <div class="bd-bar"><i id="bdBarMini"></i></div>
          <div class="task-msg" id="bdMsg" role="status" aria-live="polite"></div>
        </div>
        <div class="card" id="gaCard" hidden>
          <div class="row"><div class="bd-title"><b>任選徽章簽到</b></div><small class="muted" title="任選轉蛋市場，每天 4:00 換日；發送到 11/30 03:59，12/1 起這張卡會消失">到 11/30</small><span id="gaPill" class="pill end">待機</span></div>
          <div class="task-opts ga-phones" id="gaPhones">
            <label class="bd-once"><input type="checkbox" value="iphone8" checked> iPhone 8</label>
            <label class="bd-once" title="長時間跑會嚴重發燙"><input type="checkbox" value="iphone7"> iPhone 7</label>
          </div>
          <div class="task-foot"><p id="gaCount"></p>
            <button class="btn primary sm" id="gaStart" onclick="gaStart()"><svg class="i"><use href="#i-play"/></svg>開始</button>
            <button class="btn danger sm" id="gaStop" onclick="gaStop()">停止</button></div>
          <div class="bd-bar"><i id="gaBar"></i></div>
          <div class="task-msg"><span id="gaLast"></span><span id="gaMsg" role="status" aria-live="polite"></span></div>
        </div>
        <div class="card" id="trCard">
          <div class="row"><div class="bd-title"><b>訓練冒險</b></div><span class="i-tip" title="單人打 NEW 關卡（首次通關送寶珠）；不點獎勵關卡；小帳輪流換帳號，打輸就換下一個。">i</span><span id="trPill" class="pill end">待機</span></div>
          <div class="task-opts ga-phones" id="trDevs">
            <label class="bd-once"><input type="checkbox" value="ipad" checked> iPad</label>
            <label class="bd-once"><input type="checkbox" value="iphone8" checked> iPhone 8</label>
            <label class="bd-once" title="長時間跑會嚴重發燙"><input type="checkbox" value="iphone7"> iPhone 7</label>
            <label class="bd-once" title="還沒在這支腳本實測過"><input type="checkbox" value="main16pm"> 主手機</label>
            <label class="bd-once"><input type="checkbox" id="trOnce"> 只打 1 關</label>
          </div>
          <div class="task-foot"><p id="trCount"></p>
            <button class="btn primary sm" id="trStart" onclick="trStart()"><svg class="i"><use href="#i-play"/></svg>開始</button>
            <button class="btn danger sm" id="trStop" onclick="trStop()">停止</button></div>
          <div class="bd-bar"><i id="trBar"></i></div>
          <div class="task-msg"><span id="trNote"></span><span id="trMsg" role="status" aria-live="polite"></span></div>
        </div>
      </div>
      <div id="bdDevices" class="bd-devs" aria-label="裝置"></div>
      <div class="card">
        <div class="bd-head">
          <h3>今天的帳號</h3>
          <span class="bd-count" id="bdCount"></span>
          <span class="seg" id="bdFilter">
            <button data-f="all" onclick="bdSetFilter('all')">全部</button>
            <button data-f="todo" onclick="bdSetFilter('todo')">未刷</button>
            <button data-f="done" onclick="bdSetFilter('done')">完成</button>
            <button data-f="failed" onclick="bdSetFilter('failed')">失敗</button>
          </span>
        </div>
        <div class="bd-bar"><i id="bdBar"></i></div>
        <div id="bdAccounts" class="bd-accs"></div>
      </div>
    </div>
  </section>
</main>
'''
cut('  <section class="side">', '<footer class="logdock" id="logDock">', SIDE + '\n')

# 日誌列右邊：除錯用的兩項
rep('''  <button class="logbar" type="button" onclick="toggleLog()" aria-controls="logPanel" aria-expanded="false" id="logToggle">
    <svg class="i"><use href="#i-up"/></svg><b>日誌</b><span class="lastlog" id="lastLog">—</span><small id="logAge"></small>
  </button>''', '''  <div class="logbar-wrap">
  <button class="logbar" type="button" onclick="toggleLog()" aria-controls="logPanel" aria-expanded="false" id="logToggle">
    <svg class="i"><use href="#i-up"/></svg><b>日誌</b><span class="lastlog" id="lastLog">—</span><small id="logAge"></small>
  </button>
  <span class="dbg" id="capWrap" hidden title="把每回合的決策畫面存成檔給指揮艙看；不影響腳本辨識">存決策畫面<label class="switch"><input type="checkbox" id="capSw"><i></i></label></span>
  <span class="dbg"><span id="fStore">—</span><button class="btn sm" onclick="purge()">清理暫存</button></span>
  </div>''')

# ============================ JS ============================
# 分頁與模式
rep("  if (!document.getElementById('pane-' + t)) t = 'run';   // 舊版的「日誌」分頁已移到底部日誌列",
    "  if (t === 'team' || t === 'settings' || !document.getElementById('pane-' + t)) t = 'run';")
rep("  document.querySelector('main').classList.toggle('solo', t === 'cooperate' || t === 'bond');",
    "  document.querySelector('main').classList.toggle('solo', t === 'bond');\n  document.querySelector('.side').dataset.view = t;")
rep("  document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === t));\n  document.querySelectorAll('.pane').forEach(p => p.hidden = p.id !== 'pane-' + t);",
    """  document.querySelectorAll('#tabs button[data-page]').forEach(b => b.classList.toggle('on', (b.dataset.page === 'daily') === (t === 'bond')));
  document.querySelectorAll('#modeSeg button').forEach(b => b.classList.toggle('on', b.dataset.m === t));
  $('modeSeg').hidden = $('modeNote').hidden = t === 'bond';
  $('modeNote').textContent = MODE_NOTE[t] || '';
  const vis = PANES[t];
  document.querySelectorAll('.pane').forEach(p => p.hidden = !vis.includes(p.id.slice(5)));
  $('viewerLive').hidden = t === 'cooperate'; $('coBoardWrap').hidden = t !== 'cooperate';
  $('toolBar').hidden = t !== 'assist'; $('layerSeg').hidden = t === 'assist';""")
rep("function setTab(t) {", """const PANES = {run: ['run', 'team', 'settings'], assist: ['assist'], cooperate: ['cooperate'], bond: ['bond']};
const MODE_NOTE = {run: '腳本決定角度並出手', assist: '你決定、你自己出手；只幫你算反彈，不碰手機', cooperate: '你決定角度，Mac 出手'};
let mode3 = 'run';
function setPage(p) { store.set('ms_page', p); setTab(p === 'daily' ? 'bond' : mode3); }
function setMode3(m) { mode3 = m; store.set('ms_mode', m); setTab(m); }
function setUi(m) { document.documentElement.dataset.ui = m; store.set('ms_ui', m); $('themeBtn').textContent = m === 'light' ? '☾ 暗色' : '☀ 亮色'; }
function toggleUi() { setUi(document.documentElement.dataset.ui === 'light' ? 'dark' : 'light'); }
function setTab(t) {""")
cut("document.querySelectorAll('#tabs button').forEach(b => b.onclick = () => setTab(b.dataset.tab));", "/* =====================================================================\n * 頂部：狀態、開始/停止",
    """document.querySelectorAll('#tabs button[data-page]').forEach(b => b.onclick = () => setPage(b.dataset.page));
document.querySelectorAll('#modeSeg button').forEach(b => b.onclick = () => setMode3(b.dataset.m));
setUi(store.get('ms_ui', 'dark'));

""")
rep("  renderAll(); setTab(store.get('ms_tab', 'run'));",
    "  renderAll();\n  mode3 = ['run', 'assist', 'cooperate'].includes(store.get('ms_mode', 'run')) ? store.get('ms_mode', 'run') : 'run';\n  setPage(store.get('ms_page', 'battle'));")
rep("body[data-tab=bond]:not(.farm-on) .farm-only { display: none !important; }",
    "body:not([data-tab=run]):not(.farm-on) .farm-only { display: none !important; }")

# 進度環與場次軌道
rep("""  if (mine && tel.run_idx) $('nowBig').innerHTML = `${tel.run_idx}<small> / ${tel.total_runs || '?'} 場</small>&nbsp; ${String(tel.turn_count || 0).padStart(2, '0')}<small> 回合</small>`;
  else $('nowBig').textContent = running() ? '…' : '待機中';""",
    """  const ri = mine && tel.run_idx ? tel.run_idx : 0, rt = (mine && tel.total_runs) || runs;
  $('ringNum').textContent = ri || '—'; $('ringTot').textContent = `/ ${rt} 場`;
  $('ringArc').style.strokeDasharray = `${ri && rt ? Math.min(1, ri / rt) * 327 : 0} 327`;
  $('nowBig').textContent = mine && tel.run_idx ? `回合 ${tel.turn_count || 0}` : running() ? '準備中' : '待機中';
  const ss = mine && tel.session ? tel.session : {}, okN = ss.runs_cleared || 0, ngN = ss.runs_failed || 0, nT = Math.max(1, Math.min(rt, 40));
  $('track').style.gridTemplateColumns = `repeat(${nT}, minmax(0, 1fr))`;
  $('track').innerHTML = Array.from({length: nT}, (_, i) => `<i class="${i < okN ? 'ok' : i < okN + ngN ? 'ng' : running() && i === okN + ngN ? 'now' : ''}"></i>`).join('');""")

# 隊伍：四顆球
cut("  $('team').innerHTML = [1, 2, 3, 4].map(s => {", "  renderGauge();\n}", """  const canAim = has('priority_target_slot');
  $('team').innerHTML = [1, 2, 3, 4].map(s => {
    const u = team[s] || {name: `${s} 號位`, role: ''};
    return `<div class="member ${firing === s ? 'firing' : ''} ${canAim && prio === s ? 'prio' : ''}">
      <button class="face" style="background-image:${avatar(s)}" ${canAim ? `onclick="setTarget(${s})" title="設為優先目標（友情對象）"` : 'disabled'}><i>${ORD[s]}</i></button>
      <input value="${esc(u.name || '')}" maxlength="20" aria-label="${ORD[s]} 名稱" title="${esc(u.role || '')}" onchange="renameSlot(${s}, this.value)">
    </div>`;
  }).join('');
""")
rep("  $('gaugeBig').innerHTML = `${g}<small> ms</small>`;", "  $('gaugeBig').textContent = `${g} ms`;")
rep("""  $('gaugeNote').textContent = same ? '440 ms 實測對大多數角色都適用，一次套用到全隊。'
    : `目前各隊員不一致（${v.join(' / ')} ms）。拉動上面的數值會把全隊統一成同一個值。`;""",
    """  $('gaugeNote').hidden = same;
  $('gaugeNote').textContent = same ? '' : `各隊員不一致（${v.join(' / ')} ms），拉動會統一成同一個值。`;""")
rep("$('gaugeRange').oninput = e => { $('gaugeBig').innerHTML = `${e.target.value}<small> ms</small>`; };",
    "$('gaugeRange').oninput = e => { $('gaugeBig').textContent = `${e.target.value} ms`; };")
rep("if (tab === 'team') renderTeam();", "if (tab === 'run') renderTeam();")

# 設定：開關變成一排按鍵，其餘只留幫手排名；拉射、節奏不再放介面
cut("const KNOB_GROUPS = [", "/* ---------- 追憶書庫 ---------- */", r"""/* 開關：排成一列的按鍵（亮＝開）。keys 有多個時一起寫（同一件事在不同腳本用不同名字）。
   拉射距離、起手按壓、三個節奏值是校正值，不放介面（留在 config.json）；節奏由腳本自己量測調整。 */
const TOGS = [
  {keys: ['enable_extra_chest'], label: '寶箱+2', tip: '寶箱 +2（2100 徽章道具）', def: true},
  {keys: ['allow_stamina_cans'], label: '體力罐', tip: '體力不足時用體力罐；不會用寶珠', def: true},
  {keys: ['allow_helper_cans'], label: '幫手罐', tip: '幫手體力罐；預設關閉，用掉很可惜', def: false},
  {keys: ['enable_hp_minus_10'], label: 'HP−10%', tip: '敵人 HP −10%（4200 徽章道具）', def: true},
  {keys: ['accept_extra_stage', 'handle_ex'], label: '追加關', tip: '0 接關通關後出現追加（EX）關卡時挑戰', def: true},
  {keys: ['allow_helper_refresh'], label: '刷新幫手', tip: '找不到合適幫手時重新整理清單', def: true},
  {keys: ['auto_strike_shot'], label: '自動SS', tip: 'BOSS 戰自動使用 Strike Shot', def: true},
];
const RANGES = [
  {keys: ['helper_top_n', 'top_n_helpers'], label: '幫手只選前幾名', min: 1, max: 10, step: 1, def: 5},
];
function renderSettings() {
  const togs = $('quickTogs'); togs.replaceChildren();
  TOGS.forEach(k => {
    const keys = k.keys.filter(has); if (!keys.length) return;
    const on = (cfg[keys[0]] ?? k.def) !== false;
    const b = document.createElement('button'); b.type = 'button'; b.className = 'tog' + (on ? ' on' : ''); b.textContent = k.label; b.title = k.tip;
    b.setAttribute('aria-pressed', on);
    b.onclick = () => patch(Object.fromEntries(keys.map(x => [x, !on]))).then(renderSettings);
    togs.appendChild(b);
  });
  const box = $('knobGroups'); box.replaceChildren();
  const rs = RANGES.map(k => [k, k.keys.filter(has)]).filter(([, keys]) => keys.length);
  if (rs.length) {
    const card = document.createElement('div'); card.className = 'card';
    rs.forEach(([k, keys]) => {
      const v = cfg[keys[0]] ?? k.def;
      const row = document.createElement('div'); row.className = 'knob';
      row.innerHTML = `<div class="hd"><span>${k.label}</span><output>${parseInt(v, 10)}</output></div><input type="range" min="${k.min}" max="${k.max}" step="${k.step}" value="${v}">`;
      const r = row.querySelector('input'), out = row.querySelector('output');
      r.oninput = () => { out.textContent = r.value; };
      r.onchange = () => patch(Object.fromEntries(keys.map(x => [x, parseInt(r.value, 10)])));
      card.appendChild(row);
    });
    box.appendChild(card);
  }
  $('capWrap').hidden = !has('board_capture');
  $('capSw').checked = cfg.board_capture !== false;
  $('capSw').onchange = e => patch({board_capture: e.target.checked});
  renderLibrary();
  const setPane = $('pane-settings');
  const any = !$('libCard').hidden || !$('semiCard').hidden || !$('stageNote').hidden || box.children.length > 0;
  document.querySelector('.side').classList.toggle('no-set', !any);
}

""")
cut("const LIB_SELECTS = [", "const LIB_KNOWN = ", """const LIB_SELECTS = [
  {key: 'library_filter_difficulty', label: '難度', def: '極', opts: [['極', '極'], ...['黎絕', '轟絕', '爆絕', '超絕', '超究極', '激究極', '究極'].map(d => [d, d + '（待記錄畫面）', true])]},
];
""")
rep("  $('libModeWarn').hidden = (cfg.library_mode ?? 'sweep') !== 'single';",
    "  $('libModeWarn').hidden = (cfg.library_mode ?? 'sweep') !== 'single';\n  $('libModeWarn').textContent = '設定檔裡的模式是「單關周回」，這個模式還沒做完，按開始腳本會直接停止。';")
rep("  $('stageNote').hidden = !note; $('stageNoteText').textContent = note || '';",
    "  const hadNote = !$('stageNote').hidden;\n  $('stageNote').hidden = !note; $('stageNoteText').textContent = note || ''; $('stageNoteText').title = note || '';\n  if (hadNote !== !!note) renderSettings();")

# 角度統一成「0° 向右、90° 向上」
rep("    const deg = (Math.atan2(uy * H, ux * W) * 180 / Math.PI + 360) % 360;", "    const deg = (Math.atan2(-uy * H, ux * W) * 180 / Math.PI + 360) % 360;")
rep("    const deg = (Math.atan2(dir[1], dir[0]) * 180 / Math.PI + 360) % 360;\n    $('hudAngle').textContent = `${deg.toFixed(1)}°${A.locked ? ' （已固定）' : ''}`;",
    "    const deg = (Math.atan2(-dir[1], dir[0]) * 180 / Math.PI + 360) % 360;\n    $('hudAngle').textContent = `${deg.toFixed(1)}°${A.locked ? ' （已固定）' : ''}`;\n    $('aAngle').textContent = `${deg.toFixed(1)}°`;")
rep("    $('hudPath').textContent = (hole && layers.hole ? '⚠ 會掉進黑洞｜' : '') + (w.length ? `依序碰 ${w.join(' → ')}` : '直射不碰牆') + '｜虛線＝手指要往反方向拉';",
    "    $('hudPath').textContent = (hole && layers.hole ? '⚠ 會掉進黑洞｜' : '') + (w.length ? `依序碰 ${w.join(' → ')}` : '直射不碰牆') + '｜虛線＝手指要往反方向拉';\n    $('aPath').textContent = (hole && layers.hole ? '⚠ 會掉進黑洞　' : '') + (w.length ? w.join(' → ') : '直射');")
rep("  if (!A.ball) { $('hudAngle').textContent = '—'; $('hudPath').textContent = '先點一下你要發射的球'; return; }",
    "  if (!A.ball) { $('hudAngle').textContent = '—'; $('hudPath').textContent = '先點一下你要發射的球'; $('aAngle').textContent = '—'; $('aPath').textContent = '先選球'; return; }")
rep("$('hudAngle').textContent = '—'; $('hudPath').textContent = '腳本的瞄準線在「決策畫面」；自己玩請用「手動輔助」';",
    "$('hudAngle').textContent = '—'; $('hudPath').textContent = '腳本的瞄準線在「決策」畫面';")
rep("function assistReset() {", """const upDeg = a => ((360 - a) % 360);   // 內部角度 y 軸朝下；顯示一律「0° 向右、90° 向上」
function aNudge(d) {
  if (!A.ball || !A.aim) { toast('先選球、再點一下固定方向'); return; }
  const a = (Math.atan2(-A.aim[1], A.aim[0]) * 180 / Math.PI + d) * Math.PI / 180;
  A.aim = [Math.cos(a), -Math.sin(a)]; A.locked = true; paintAssist(); draw();
}
function routeSvg(r, i) {
  const pb = playBox(), m = 26;
  const pts = r.pts.map(p => p.map(v => v.toFixed(0)).join(',')).join(' '), e = r.pts[r.pts.length - 1];
  return `<svg viewBox="${pb.x0 - m} ${pb.y0 - m} ${pb.x1 - pb.x0 + 2 * m} ${pb.y1 - pb.y0 + 2 * m}" preserveAspectRatio="xMidYMid meet">` +
    `<rect x="${pb.x0}" y="${pb.y0}" width="${pb.x1 - pb.x0}" height="${pb.y1 - pb.y0}" fill="none" stroke="rgba(255,255,255,.18)" stroke-width="3"/>` +
    `<polyline points="${pts}" fill="none" stroke="${ROUTE_COLORS[i]}" stroke-width="9" stroke-linejoin="round" ${r.hole ? 'stroke-dasharray="14 12"' : ''}/>` +
    `<circle cx="${r.pts[0][0]}" cy="${r.pts[0][1]}" r="22" fill="none" stroke="#fff" stroke-width="7"/>` +
    `<circle cx="${e[0]}" cy="${e[1]}" r="22" fill="none" stroke="#7CC4F5" stroke-width="7"/></svg>`;
}
function assistReset() {""")
rep("  $('routesCard').hidden = !A.tgt;\n  if (A.tgt) {",
    "  if (!A.tgt) { $('routesInfo').textContent = ''; $('routes').innerHTML = '<div class=\"empty\">先點「選球」，再點「目標」，這裡會列出打得到的路線。</div>'; }\n  if (A.tgt) {")
cut("    $('routes').innerHTML = A.routes.length ? A.routes.map((r, i) => `<button class=\"route", "    $('routes').querySelectorAll('.route').forEach(b => {",
    """    $('routes').innerHTML = A.routes.length ? A.routes.map((r, i) => {
      const walls = r.nb === 0 ? '直射' : simulate(A.ball, [Math.cos(r.a * Math.PI / 180), Math.sin(r.a * Math.PI / 180)], r.nb).walls.slice(0, r.nb).join(' → ');
      return `<button class="route ${A.hoverRoute === i ? 'on' : ''}" data-i="${i}" title="容許 ±${(r.width / 2).toFixed(1)}°">${routeSvg(r, i)}<b>${upDeg(r.a).toFixed(1)}°</b><small>${walls}</small>${r.hole ? '<span class="risk">經過黑洞</span>' : ''}</button>`;
    }).join('') : '<div class="empty">這個反彈次數內沒有路線打得到；試試調高反彈次數或命中範圍。</div>';
""")
rep("  $('assistSrc').textContent = useLive() ? '即時畫面' : '用最後一張決策畫面';", "  $('assistSrc').textContent = useLive() ? '' : '沒有即時畫面，用的是最後一張決策畫面';")

# 每日：長說明改成滑鼠提示，進度放在任務卡上
rep("  document.getElementById('bdModeNote').textContent = s.mode === 'auto'", "  document.getElementById('bdMode').title = s.mode === 'auto'")
rep("  document.getElementById('bdBar').style.width = total ? (100 * s.done / total) + '%' : '0';",
    "  document.getElementById('bdBar').style.width = total ? (100 * s.done / total) + '%' : '0';\n  document.getElementById('bdBarMini').style.width = total ? (100 * s.done / total) + '%' : '0';\n  document.getElementById('bdCountMini').innerHTML = `今天 ${s.done} / ${total}` + (s.failed ? `　<span style=\"color:var(--red)\">失敗 ${s.failed}</span>` : '');")
rep("""  document.getElementById('gaCount').innerHTML = `遊戲日 ${g.day}　已處理 ${done} / ${g.total}　` +
    `<span>領到 ${g.got}</span>　<span class="off">先前已領 ${g.already}</span>` +""",
    """  document.getElementById('gaCount').innerHTML = `今天 ${done} / ${g.total}　` +""")
rep("""    (g.left ? `　<span class="off">還剩 ${g.left}</span>` : '　全部完成');""", """    (g.left ? '' : '全部完成');
  document.getElementById('gaCount').title = `遊戲日 ${g.day}：領到 ${g.got}、先前已領 ${g.already}、還剩 ${g.left}`;""")
rep("""  document.getElementById('trCount').innerHTML = `小帳打完 ${t.no_new || 0} / ${t.total || 0}　<span>今天過關 ${t.clears_today || 0} 關</span>` +
    (t.lost ? `　<span class="off">今天打輸 ${t.lost} 個（明天再試）</span>` : '') +""",
    """  document.getElementById('trCount').innerHTML = `小帳 ${t.no_new || 0} / ${t.total || 0}　過關 ${t.clears_today || 0}` +
    (t.lost ? `　<span class="off">打輸 ${t.lost}</span>` : '') +""")
rep("    (ipad === 'no_new' ? '　<span class=\"off\">iPad 已沒有 NEW</span>' : '');", "    (ipad === 'no_new' ? '　<span class=\"off\">iPad 已打完</span>' : '');")

# 代打：由指揮艙啟動／停止 assist.py
rep("coPoll(); setInterval(coPoll, 1000);", """let coRunning = false;
async function coRunPoll() {
  try { coRunning = !!(await (await fetch('/api/assist/running')).json()).running; } catch (e) { return; }
  $('coRun').textContent = coRunning ? '結束代打' : '啟動代打'; $('coRun').className = 'btn sm ' + (coRunning ? 'danger' : 'primary');
  $('coInBattle').disabled = coRunning;
}
async function coRunToggle() {
  const r = await post(coRunning ? '/api/assist/stop' : '/api/assist/start', {in_battle: $('coInBattle').checked});
  if (!r.ok) toast(r.msg || '失敗'); else toast(coRunning ? '代打已結束，手機已釋放' : '代打啟動中…');
  coRunPoll();
}
coPoll(); setInterval(coPoll, 1000); coRunPoll(); setInterval(() => { if (tab === 'cooperate') coRunPoll(); }, 2000);""")
rep("    $('coClickHelp').textContent = '點擊盤面設定方向；找不到球時，先切換「改球位置」。';", "    $('coClickHelp').textContent = '點盤面設定方向';", 1)
rep("  $('coClickHelp').textContent = coMove ? '點擊盤面上的球心來改球位置，再切回設定方向。' : '點擊盤面設定方向；找不到球時，先切換「改球位置」。';",
    "  $('coClickHelp').textContent = coMove ? '點球心改位置' : '點盤面設定方向';")
rep("    $('coReason').textContent = state.proposal?.reason || (state.status === 'IDLE' ? '尚未收到協助狀態，請先啟動協助程式。' : '目前沒有提案理由');",
    "    $('coReason').textContent = state.proposal?.reason || (state.status === 'IDLE' ? '還沒啟動。先在遊戲裡換好隊伍，再按「啟動代打」。' : '目前沒有提案理由');")

out = os.path.join(ROOT, "console_v3.html")   # 不直接覆蓋 console.html；確認後再手動換
open(out, "w", encoding="utf-8").write(s)
print("已產生 console_v3.html", len(s))
