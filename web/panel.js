// 楽曲情報パネルの描画（panel.html・panel_vertical.html で共通）。横と縦で違うのは、CSS の大きさ・並びと、曲名の大きさの一覧だけ。
// 状態が届くたびに render が呼ばれ、見出し → 履歴を出すか曲情報を出すか → 曲情報 → 文字の大きさの調整、の順に書き換える

const opt = {
  best: isOn("best"),        // 自己ベスト（BEST）欄
  power: isOn("power"),      // 譜面ごとの DJ POWER
  result: isOn("result"),    // リザルト画面での結果
  history: isOn("history"),  // 選曲中とリザルト画面の履歴（history.js）
  jacket: isOn("jacket"),
};
const DIFF_NAMES = { NM: "NORMAL", HD: "HARD", MX: "MAXIMUM", SC: "SC" };
const IDLE_TITLE = "選曲中…";

let titleSizes = [];  // 曲名の文字の大きさ（長い曲名は順に縮める）
let titleText = "", levelText = "";
let lastChart = "";   // 表示中の譜面。変わったときだけ、切り替えの演出を出す

// ── 文字の大きさの調整 ──

// 曲名は、収まるまで縮めてから省略記号
function fitTitle() {
  const el = $("title");
  for (const size of titleSizes) {
    el.style.fontSize = size + "px";
    setDots(el, titleText);
    if (el.scrollWidth <= el.clientWidth + 1) break;
  }
}

// 下の段がはみ出すときは、全体を詰める
function fitChart() {
  const row = document.querySelector(".chart");
  row.classList.remove("tight");
  setDots($("lv"), levelText);
  if (row.scrollWidth > row.clientWidth + 1) {
    row.classList.add("tight");
    setDots($("lv"), levelText);
  }
}

// ── 見出しと履歴 ──

// 選曲中かどうかはブリッジの phase で判断する。まだ画面を認識していない・曲が届いていない（unknown）ときも、プレイ中とは限らないので選曲中とみなす
const isChoosing = st => st.phase === "select" || st.phase === "unknown";

// 選曲中は HISTORY（曲情報を出しているときも）、プレイ中は NOW PLAYING、リザルト画面では RESULT、自己ベスト更新時は NEW RECORD!（色が変わって揺れる）
function renderTag(st, view) {
  const pb = !!(view && view.result && view.result.is_pb);
  let text = isChoosing(st) ? "HISTORY" : "NOW PLAYING";
  if (view && (view.result || view.noData)) text = pb ? "NEW RECORD!" : "RESULT";
  setLabel($("tag"), text);
  $("tag").classList.toggle("pb", pb);
}

// 選曲中とリザルト画面は、曲情報の代わりに履歴を出す。隠れた要素は幅を測れないので、曲情報の大きさの調整より前に呼ぶ
function renderHistory(st, view) {
  const past = (opt.history && st.history) || { session: [], chart: [] };
  if (opt.history && st.history && opt.result && view && view.inResult) {
    const s = st.song;
    // Overmax が結果を送らないプレイ（80% 未満）の RATE は、プレイ記録に入ってから出す
    const now = past.chart.find(p => p.current);
    const rate = view.result ? view.result.rate : (now ? now.rate : null);
    showHistory("chart", past.chart, { title: s.title || "", mode: s.mode, diff: s.diff, level: s.level, rate });
  } else {
    // まだプレイしていなくても、曲情報（プレイ中と同じ内容）ではなく空の一覧を出す
    showHistory(isChoosing(st) && opt.history ? "session" : "", past.session, null);
  }
}

// ── 曲情報 ──

// 曲が届いていないとき
function renderIdle() {
  $("pack").textContent = "";
  paint($("pack"), "dlc", null);
  titleText = IDLE_TITLE;
  $("title").classList.add("idle");
  fitTitle();
  $("artist").textContent = "";
  setJacket(null);
  lastChart = "";
}

// 収録DLC・曲名・作曲者・譜面。色分けは、収録DLC はパックごと、ボタン数・難易度は値ごと（色は colors.css）
function renderSong(s) {
  $("pack").textContent = s.dlc_name || s.dlc || "";
  titleText = s.title || "";
  $("title").classList.remove("idle");
  $("artist").textContent = s.composer || "";
  setLabel($("mode"), s.mode || "");
  setLabel($("diff"), DIFF_NAMES[s.diff] || s.diff || "");
  paint($("pack"), "dlc", s.dlc);
  paint($("mode"), "mode", s.mode);
  paint($("diff"), "diff", s.diff);
  // 公式レベル + 括弧つきの V-Archive 非公式難易度（無い譜面では括弧ごと出さない）
  levelText = s.level != null ? "Lv. " + s.level : "";
  $("floor").textContent = s.floor_name ? "(" + s.floor_name + ")" : "";
}

// 自己ベスト（リザルト画面では今回の RATE。結果が届かなければ「—」）と、その左の MAX COMBO / PERFECT PLAY のマーク
function renderBest(s, view) {
  const inResult = !!(view.result || view.noData);
  const shown = view.result || (view.noData ? {} : { rate: s.best_rate, is_max_combo: s.is_max_combo });
  const known = typeof shown.rate === "number";
  $("best-label").textContent = inResult ? "RATE" : "BEST";
  setDots($("best-value"), fmtRate(shown.rate));
  document.body.classList.toggle("no-best", !inResult && !opt.best);
  // 100.00% は PERFECT PLAY（pp）、MAX COMBO は mc。マークの画像は colors.css
  const mark = !known ? "" : (shown.rate >= 99.995 ? "pp" : (shown.is_max_combo ? "mc" : ""));
  if (mark) $("mark").dataset.best = mark; else delete $("mark").dataset.best;
  $("best-bar").style.width = (known ? Math.max(0, Math.min(100, shown.rate)) : 0) + "%";
}

// この譜面の DJ POWER（V-Archive の記録。リザルト画面でも自己ベストの値）。V-Archive の設定が無ければ欄ごと出さない
function renderPower(st) {
  const { dj_power: power, dj_power_max: max } = st.song;
  const known = typeof power === "number";
  document.body.classList.toggle("no-power", !opt.power || !(st.dj_class && st.dj_class.enabled));
  setDots($("power-value"), known ? power.toFixed(4) : "—");  // ゲームのリザルト画面と同じ小数第 4 位まで

  // aero のバー: その譜面の最大の DJ POWER に対する割合。最大値（小数第 4 位まで同じ）なら金色にする
  const hasMax = known && max > 0;
  const full = hasMax && Math.round(power * 1e4) >= Math.round(max * 1e4);
  const ratio = !hasMax ? 0 : (full ? 100 : Math.max(0, power / max * 100));
  $("power-bar").style.width = ratio + "%";
  $("power-bar").classList.toggle("full", full);
  $("power-pct").style.setProperty("--pct", ratio + "%");  // win9x で、バーの上と外で文字色を変えるのに使う
  // 最大値に届いていないのに 100.00% と出ないよう、% は小数第 3 位を切り捨てる
  $("power-pct").textContent = hasMax ? (Math.floor(ratio * 100 + 1e-6) / 100).toFixed(2) + "%" : "";
}

// ── 全体 ──

function render(st) {
  const s = st.song;
  setStatus(!st.connected ? "Overmax 未接続" : (!s ? "楽曲を検出待ち" : ""));
  document.body.classList.toggle("idle", !s);
  const view = s ? resultView(st, opt.result) : null;
  renderTag(st, view);
  renderHistory(st, view);
  if (!s) {
    renderIdle();
    return;
  }
  renderSong(s);
  renderBest(s, view);
  renderPower(st);
  setJacket(opt.jacket ? s.song_id : null);

  const chart = [s.song_id, s.mode, s.diff].join("|");
  if (chart !== lastChart) restart($("info"));
  lastChart = chart;
  fitTitle();
  fitChart();
}

// 各 HTML から呼ぶ。sizes は曲名の文字の大きさの一覧（common.js の pickSizes を参照）
function startPanel(sizes) {
  setupTheme(CYAN);
  titleSizes = pickSizes(sizes);
  onFontsReady(() => {
    if (lastChart) { fitTitle(); fitChart(); }
    redrawHistory();
  });
  if (opt.history) showHistory("session", [], null);  // 最初の状態が届くまでも、見出し（HISTORY）と中身をそろえておく
  startPage(render);
}
