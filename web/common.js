// すべてのページで使う共通の処理。各ページの <script> より先に読み込む
//   並び: URL パラメータ → 小さな部品 → 窓のデザイン（theme）→ 文字（ドットの字形・色分け）→ ジャケット → リザルト画面の判定 → 受信の開始
// ビルドはしないので、どのファイルも普通の <script> で読み込む。ここの関数と定数は、そのままほかのファイルから使える。
// 名前をブラウザが持っているもの（status・top・history・name など）と重ねないこと

// ── URL パラメータ ──
const query = new URLSearchParams(location.search);
const isOn = key => query.get(key) !== "0";   // 既定で有効（key=0 で無効にする）
const isSet = key => query.get(key) === "1";  // 既定で無効（key=1 で有効にする）
const COLORS = isOn("colors");  // ボタン数・難易度・収録DLC などを色分けする
const DEBUG = isSet("debug");   // 未接続・未検出のときに状態を表示する
const POLL_MS = Math.max(150, Number(query.get("poll")) || 400);  // 通知（WebSocket）を使えないとき、状態を確認する間隔

// ── 小さな部品 ──
const $ = id => document.getElementById(id);
const fmtRate = (v, none = "—") => (typeof v === "number" ? v.toFixed(2) + "%" : none);

// 切り替えの演出（CSS の .swap）を最初からやり直す
function restart(el) {
  el.classList.remove("swap");
  void el.offsetWidth;  // ここで一度描かせないと、外してつけ直したことにならない
  el.classList.add("swap");
}

function setStatus(msg) {
  const el = $("status");
  el.textContent = msg;
  el.style.display = DEBUG && msg ? "block" : "none";
}

// Web フォントを読み込んだあとに呼ぶ（文字の幅が変わるので、大きさを測り直す）
function onFontsReady(fn) {
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(fn);
}

// ── 窓のデザイン（theme）とアクセント色 ──
// theme の値と、DJ POWER などに使う既定のアクセント色。どれも aero の配置（各 HTML の :root.theme-aero）を使い、
// aero 以外は themes.css（:root.theme-win9x など）が色と形を上書きする。palette は使わない
const WIN_THEMES = { aero: "#1C93D6", win9x: "#000080", winxp: "#245EDC", winvista: "#14857B" };
const LIME = "#C5F04A", PINK = "#FF8AD8", CYAN = "#6EE7F2";
let theme = "", aero = false;  // setupTheme が決める。呼ばないページ（overlay.html）には窓のデザインが無い

// pop: palette=pop（既定。レイアウトの 3 色使いの配色）のときの、そのパネルの色
function setupTheme(pop) {
  const root = document.documentElement;
  theme = query.get("theme") || "";
  aero = Object.hasOwn(WIN_THEMES, theme);
  if (aero) root.classList.add("theme-aero", "theme-" + theme);
  if (aero && isSet("frame")) root.classList.add("framed");  // 窓の枠と地も描く（themes.css。背景画像を使わないとき）

  const hex = v => (/^[0-9a-fA-F]{6}$/.test(v || "") ? "#" + v : null);
  const palettes = { pop, lime: LIME, pink: PINK, cyan: CYAN };
  const accent = hex(query.get("accent")) || (aero ? WIN_THEMES[theme] : palettes[query.get("palette")] || pop);
  root.style.setProperty("--accent", accent);
  root.style.setProperty("--hot", accent.toUpperCase() === PINK ? LIME : PINK);  // NEW RECORD! などの目立たせる色
}

// 収まるまで順に縮めていく、文字の大きさの一覧。win9x は、字形がそろっている大きさだけを使う（themes.css を参照）
const sizesFrom = (max, min) => Array.from({ length: max - min + 1 }, (_, i) => max - i);
const pickSizes = table => (theme === "win9x" ? table.win9x : (aero && table.aero) || table.normal);

// ── 文字 ──
// win9x は文字だけをドットで描く（themes.css の .t）。地のある部品の文字は span で包んで、地にはかからないようにする
function setLabel(el, text) {
  el.textContent = text;
  if (theme !== "win9x" || !text) return;
  const t = document.createElement("span");
  t.className = "t";
  t.textContent = text;
  el.replaceChildren(t);
}

// win9x の大きい文字（24px 以上）。MS UI ゴシックは 22px までの文字にドットの字形を内蔵しているので、半分の大きさで描いてから
// 縦横 2 倍に拡大する（なめらかな輪郭をあとから 2px のドットに切ると、線の太さがばらつくため）。
// 太字は昔の Windows と同じく、1 ドットずらした重ね書き。
// 字形を内蔵していない文字（ハングルなど）のなめらかさは、themes.css の --dot でなくす。
// 文字の色・大きさ・テキストが変わったら呼び直す。win9x 以外では文字を入れるだけ
const pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
const DOT_PAD = 3;          // 字形の周りの余白（はみ出す部分が欠けないように）
const DOT_ASCENT = 0.859;   // MS UI ゴシックの、文字の上端からベースラインまでの割合

function setDots(el, text) {
  if (theme !== "win9x") {
    if (el.textContent !== text) el.textContent = text;
    return;
  }
  el.textContent = text;
  el.style.wordSpacing = "";
  const cs = getComputedStyle(el), size = parseFloat(cs.fontSize), n = Math.round(size / 2);  // n: 元の字形の大きさ
  if (!text || size < 24) return;

  // 空白は文字のまま残すので、ドットの字形の空白と同じ幅になるように広げる
  const use = px => { pen.font = `400 ${px}px ${cs.fontFamily}`; pen.letterSpacing = "1px"; };
  use(size);
  const space = pen.measureText(" ").width;
  use(n);
  el.style.wordSpacing = (pen.measureText(" ").width * 2 - space) + "px";

  let color = cs.color;
  if (el.dataset.tier === "lord") {  // 縦のグラデーション（colors.css の --tier-gradient と同じ配色）
    color = pen.createLinearGradient(0, DOT_PAD, 0, DOT_PAD + n);
    color.addColorStop(0.45, cs.getPropertyValue("--tier-lord-top").trim());
    color.addColorStop(0.7, cs.getPropertyValue("--tier-lord-bottom").trim());
  }
  const out = [];
  for (const word of text.split(" ")) {  // 単語ごとに分けて、折り返せるようにする
    if (out.length) out.push(" ");
    if (word) out.push(dotWord(word, n, use, color));
  }
  el.replaceChildren(...out);
  el.setAttribute("aria-label", text);
}

// 1 単語を n px の字形で描いて、2 倍に拡大した canvas を返す。use(px) は pen のフォントを決める関数
function dotWord(word, n, use, color) {
  const up = Math.round(n * DOT_ASCENT), H = n + DOT_PAD * 2;
  use(n);
  const W = Math.ceil(pen.measureText(word).width) + 2;
  pen.canvas.width = W; pen.canvas.height = H;  // 消去もかねる（設定は元に戻る）
  use(n);
  pen.fillStyle = color;
  pen.fillText(word, 2, DOT_PAD + up);
  pen.fillText(word.replace(/%$/, ""), 3, DOT_PAD + up);  // % は太字にするとつぶれる

  const c = document.createElement("canvas");
  c.width = W * 2; c.height = H * 2;
  c.style.cssText = `margin: ${-DOT_PAD * 2}px 0 ${-DOT_PAD * 2}px -4px; vertical-align: ${(up - n) * 2}px;`;
  const x = c.getContext("2d");
  x.imageSmoothingEnabled = false;
  x.drawImage(pen.canvas, 0, 0, W * 2, H * 2);
  return c;
}

// 地の色の明るさから、黒と白のうちコントラストが高い方を文字色にする
function ink(el) {
  const m = getComputedStyle(el).backgroundColor.match(/[\d.]+/g);
  if (!m || m.length < 3) return;
  const lin = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const l = 0.2126 * lin(+m[0]) + 0.7152 * lin(+m[1]) + 0.0722 * lin(+m[2]);
  // aero は文字に影がつくので、中くらいの明るさの地（8B など）では白にする
  const dark = aero ? l > 0.3 : (l + 0.05) / 0.05 >= 1.05 / (l + 0.05);
  el.style.color = dark ? "#111" : "#fff";
  el.dataset.ink = dark ? "dark" : "light";  // aero の文字の影（CSS の [data-ink]）に使う
}

// data-mode などに値をつけ、colors.css の色で塗る。on が false（既定は colors=0 のとき）か値が無いときは元の見た目。
// 収録DLC は文字色も colors.css が決めるので、ink は通さない
function paint(el, key, value, on = COLORS) {
  if (on && value) {
    el.dataset[key] = value;
    if (key !== "dlc") ink(el);
  } else {
    delete el.dataset[key];
    delete el.dataset.ink;
    el.style.color = "";
  }
}

// ── ジャケット ──
// ブリッジがまだ画像を取れていない（ダウンロード中・失敗して再試行待ち）ときは、間隔を広げながら読み直す。
// 読み直すたびに URL を変えて、失敗した応答を使い回さないようにする
const jacketUrl = (songId, tries) => "/jacket/" + songId + ".jpg" + (tries ? "?retry=" + tries : "");
const jacketRetryMs = tries => Math.min(1000 * (tries + 1), 5000);

let jacketId = null, jacketTimer = null;  // 今の曲と、読み直しの予約

// 今の曲のジャケット（#jacket）を出す。読み込めるまで前の画像を残し、届いたら差し替える。songId が null なら消す。
// onMissing は、読み込めなかったときに追加でやること（省略できる）
function setJacket(songId, onMissing) {
  if (songId === jacketId) return;
  jacketId = songId;
  clearTimeout(jacketTimer);
  if (songId == null) $("jacket").classList.remove("ok");
  else loadJacket(songId, 0, onMissing);
}

function loadJacket(songId, tries, onMissing) {
  const img = $("jacket"), src = jacketUrl(songId, tries);
  const pre = new Image();
  pre.onload = () => {
    if (jacketId !== songId) return;  // 読み込んでいるあいだに曲が変わった
    img.src = src;
    img.classList.add("ok");
  };
  pre.onerror = () => {
    if (jacketId !== songId) return;
    img.classList.remove("ok");
    if (onMissing) onMissing();
    jacketTimer = setTimeout(() => {
      if (jacketId === songId) loadJacket(songId, tries + 1, onMissing);
    }, jacketRetryMs(tries));
  };
  pre.src = src;
}

// ── リザルト画面の判定 ──
// inResult … リザルト画面にいる。画面認識が一瞬 Unknown になっても、最後に認識した画面（display_scene）で判断する
// result   … 表示中の譜面の結果（無ければ null）。on が false（result=0）なら出さない
// noData   … リザルト画面なのに結果が無い。RATE が 80% 未満のプレイは Overmax が結果を送らないので、見出しだけを RESULT にする
function resultView(st, on) {
  const s = st.song, r = st.result;
  const inResult = String(st.display_scene || st.scene || "").startsWith("Result");
  const same = r && r.song_id === s.song_id && r.mode === s.mode && r.diff === s.diff;
  const result = on && inResult && same ? r : null;
  return { inResult, result, noData: on && inResult && !result };
}

// ── 受信の開始 ──
// 状態が変わるたびに render(st) を呼ぶ（state.js の watchState）
function startPage(render, lostMessage = "ブリッジに接続できません") {
  watchState({ poll: POLL_MS, render, lost: () => setStatus(lostMessage) });
}
