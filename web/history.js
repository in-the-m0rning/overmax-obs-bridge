// 履歴（panel.html・panel_vertical.html で共通）。曲情報の代わりに出す一覧と、RATE の推移のグラフ。見た目は history.css
//   選曲中       … このセッションでプレイした譜面（view: "session"）
//   リザルト画面 … 上の段に曲名と今回の RATE、その下にその譜面のプレイ記録とグラフ（view: "chart"）
// 使うのは showHistory（出す・隠す）と redrawHistory（フォントを読み込んだあとの描き直し）

const two = n => String(n).padStart(2, "0");
const clock = d => two(d.getHours()) + ":" + two(d.getMinutes());

// 譜面のプレイ記録は日付も出す。今年より前のプレイは、時刻の代わりに年を出す
function day(d) {
  const date = two(d.getMonth() + 1) + "/" + two(d.getDate());
  return d.getFullYear() === new Date().getFullYear() ? date + " " + clock(d) : d.getFullYear() + "/" + date;
}

const chartText = p => [p.diff, p.level].filter(v => v != null && v !== "").join(" ");

// BREAK の数。0 なら MAX COMBO か PERFECT PLAY。OCR で読めなかったプレイでは分からないので空
function playNote(p) {
  if (typeof p.rate === "number" && p.rate >= 99.995) return "PERFECT PLAY";
  if (p.is_max_combo) return "MAX COMBO";
  return p.break == null ? "" : "BREAK " + p.break;
}

// ── 一覧の行 ──

// 履歴の行のジャケット。ブリッジがまだ画像を取れていないときは、行が残っている間は読み直す（common.js の loadJacket と同じ間隔）
function rowJacket(box, songId, tries = 0) {
  const img = new Image();
  img.decoding = "sync";  // 行を作り直したときに、画像が一瞬消えないようにする
  img.onerror = () => {
    img.remove();  // 壊れた画像のアイコンを出さない
    setTimeout(() => { if (box.isConnected) rowJacket(box, songId, tries + 1); }, jacketRetryMs(tries));
  };
  img.src = jacketUrl(songId, tries);
  box.replaceChildren(img);
}

// 1 行分の欄を並べる。cells は [種類, 文字] の並びで、クラスは p-種類。jacket だけは、文字の代わりに song_id を渡す
function fillRow(row, p, cells) {
  row.replaceChildren();
  for (const [kind, text] of cells) {
    const el = document.createElement("span");
    el.className = "p-" + kind;
    row.append(el);  // ink が塗ったあとの色を読むので、先に入れる
    if (kind === "jacket") rowJacket(el, text);
    else if (kind === "rate") setDots(el, text);
    else if (kind === "name") el.textContent = text;  // .t で包むと、win9x で末尾の「…」が出ない
    else setLabel(el, text);
    if (kind === "mode" || kind === "diff") paint(el, kind, p[kind]);
  }
}

// 選曲中の行: 時刻・譜面・ジャケット・曲名・RATE
const sessionCells = p => [
  ["time", clock(new Date(p.played_ms))], ["mode", p.mode], ["diff", chartText(p)],
  ...(isOn("jacket") ? [["jacket", p.song_id]] : []),
  ["name", p.title], ["rate", fmtRate(p.rate)],
];
// リザルト画面の行: 日時・RATE・BREAK の数・自己ベストを更新したプレイの印
const chartCells = p => [
  ["time", day(new Date(p.played_ms))], ["rate", fmtRate(p.rate)], ["note", playNote(p)],
  ...(p.is_new_record ? [["new", "NEW"]] : []),
];

function drawRows(view, plays) {
  const list = $("plays");
  list.replaceChildren();
  list.dataset.view = view;
  drawGraph(view === "chart" ? plays : []);  // 出すと一覧の幅が変わるので、行を作る前に描く

  const rowHeight = parseFloat(getComputedStyle(list).getPropertyValue("--row"));
  const fit = Math.floor((list.clientHeight - 4) / rowHeight);  // 欄に入る行数。4: #plays の上下の余白
  // 選曲中は古い順（新しいプレイが下に増えていく）、リザルト画面は新しい順。どちらも新しい方から、欄に入る分だけ出す
  for (const p of view === "session" ? plays.slice(-fit) : plays.slice(0, fit)) {
    const row = document.createElement("div");
    row.className = p.current ? "p-row now" : "p-row";
    list.append(row);
    fillRow(row, p, view === "session" ? sessionCells(p) : chartCells(p));
  }
  if (!plays.length) {
    const none = document.createElement("div");
    none.className = "p-none";
    list.append(none);
    setLabel(none, view === "session" ? "このセッションのプレイはまだありません" : "この譜面のプレイ記録はまだありません");
  }
}

// ── RATE の推移のグラフ ──
// 1 点が 1 プレイで、等間隔に左（古い）から右（新しい）へ並べる。線と点は実寸の SVG、目盛りの文字は HTML（win9x のドットの字形を使うため）

const GRAPH_PAD = 13;  // 端の点と目盛りの文字が欠けない余白
const GRAPH_STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50];  // 目盛りの間隔（%）

// 縦軸の目盛り。0% からではなく、出す RATE の範囲に合わせる（ほとんどのプレイが 90% 台で、0% からだと差が見えないため）。
// from・to は下と上の端の目盛りの番号で、値は番号 × step
function graphScale(rates, height) {
  const lo = Math.min(...rates), hi = Math.max(...rates);
  const rows = Math.max(2, Math.min(4, Math.floor((height - GRAPH_PAD * 2) / 24)));  // 目盛りの間は 24px 以上空ける
  const step = GRAPH_STEPS.find(s => Math.ceil(hi / s - 1e-6) - Math.floor(lo / s + 1e-6) <= rows);
  let from = Math.floor(lo / step + 1e-6), to = Math.ceil(hi / step - 1e-6);
  if (from === to) { if (from > 0) from--; else to++; }  // すべて同じ RATE
  return { step, from, to };
}

// 目盛りの文字を左に並べ、グラフの線が始まる位置を返す
function drawTicks(box, { step, from, to }, y) {
  let left = 0;
  for (let i = from; i <= to; i++) {
    const tick = document.createElement("span");
    tick.className = "g-tick";
    box.append(tick);
    setLabel(tick, (i * step).toFixed(step < 1 ? 1 : 0) + "%");
    tick.style.top = Math.round(y(i * step) - tick.offsetHeight / 2) + "px";
    left = Math.max(left, tick.offsetLeft + tick.offsetWidth);
  }
  for (const tick of box.children) tick.style.width = left - tick.offsetLeft + "px";  // 右にそろえる
  return left + 6;
}

// plays は新しい順。RATE の分かるプレイが 2 件以上あるときだけ出す（1 件だけでは推移にならないので、一覧だけにする）
function drawGraph(plays) {
  const box = $("graph"), points = plays.filter(p => typeof p.rate === "number").reverse();
  $("history").classList.toggle("graph", points.length > 1);
  box.replaceChildren();
  if (points.length < 2) return;

  const W = box.clientWidth, H = box.clientHeight;
  const scale = graphScale(points.map(p => p.rate), H), { step, from, to } = scale;
  const y = rate => H - GRAPH_PAD - (rate / step - from) / (to - from) * (H - GRAPH_PAD * 2);
  const left = drawTicks(box, scale, y);
  const x = i => left + GRAPH_PAD + i / (points.length - 1) * (W - left - GRAPH_PAD * 2);
  const many = points.length > 12;  // 点が多いときは小さくする

  let svg = "";
  for (let i = from; i <= to; i++) svg += `<path class="g-grid" d="M${left} ${Math.round(y(i * step)) + 0.5}H${W - 6}"/>`;
  svg += `<polyline class="g-line" points="${points.map((p, i) => x(i).toFixed(1) + "," + y(p.rate).toFixed(1)).join(" ")}"/>`;
  points.forEach((p, i) => {
    const r = p.current ? 6 : (many ? 2.5 : 4);  // 今回のプレイは、色だけでなく大きさでも区別する
    svg += `<rect class="g-dot${p.current ? " now" : ""}" x="${(x(i) - r).toFixed(1)}" y="${(y(p.rate) - r).toFixed(1)}" width="${r * 2}" height="${r * 2}"/>`;
  });
  box.insertAdjacentHTML("beforeend", `<svg width="${W}" height="${H}"${many ? ' class="g-many"' : ""}>${svg}</svg>`);
}

// ── 出す・隠す ──

let historyKey = "";     // 今出している中身。同じなら描き直さない
let historyView = "";    // 今出している種類と譜面。変わったときだけ、切り替えの演出を出す
let historyArgs = [""];  // 最後に渡された引数（描き直すときに使う）

// view: "session"（選曲中）/ "chart"（リザルト画面。head は上の段に出す譜面と今回の RATE）/ ""（曲情報を出す）
function showHistory(view, plays, head) {
  document.body.classList.toggle("hist", !!view);
  historyArgs = [view, plays, head];
  const key = view && JSON.stringify(historyArgs);
  if (key === historyKey) return;
  historyKey = key;

  const shown = view && view + "|" + (head ? [head.title, head.mode, head.diff].join("|") : "");
  if (shown !== historyView) restart($("history"));
  historyView = shown;
  if (!view) return;

  const headRow = document.querySelector(".p-head");
  headRow.style.display = head ? "" : "none";
  if (head) fillRow(headRow, head, [["mode", head.mode], ["diff", chartText(head)], ["name", head.title], ["label", "RATE"], ["rate", fmtRate(head.rate)]]);
  drawRows(view, plays);
}

// 中身が同じでも描き直す（グラフの目盛りは文字の幅を測って並べるので、フォントが変わるとずれる）
function redrawHistory() {
  historyKey = "";
  showHistory(...historyArgs);
}
