// DJ CLASS パネルの描画（djclass.html・djclass_vertical.html で共通）。横と縦で違うのは、CSS の大きさ・並びと、DJ CLASS を何行まで出すかだけ。
// 状態が届くたびに render が呼ばれる。値が無いあいだもパネルは出したままにする（背景画像の仮テキストを覆うため）

const opt = {
  mode: (query.get("mode") || "").toUpperCase(),  // 出すボタン数（空なら今のボタン数）
  emblem: isOn("emblem"),
};
const UP_MS = 15000;  // 上がったときの演出を出す時間
// DJ POWER は V-Archive の djPowerConversion（換算値。最大 10,000）。ブリッジのログと同じく小数第 4 位まで
const fmtPower = v => v.toLocaleString("en-US", { minimumFractionDigits: 4, maximumFractionDigits: 4 });

let classSizes = [], classLines = 1;  // DJ CLASS の文字の大きさ（長い名前は順に縮める）と、折り返せる行数
let classText = "";
let lastMode = "";

// ── DJ CLASS の文字の大きさ ──

// 1 行: 1px 未満のはみ出しでも省略記号（…）が出る。scrollWidth は整数に丸められるので、文字の実際の幅でも比べる（win9x の文字の幅は整数）
function fitsOneLine(el) {
  if (el.scrollWidth > el.clientWidth) return false;
  if (theme === "win9x") return true;
  const text = document.createRange();
  text.selectNodeContents(el);
  return text.getBoundingClientRect().width <= el.getBoundingClientRect().width;
}

// 2 行: 単語がはみ出すか、3 行以上になるときは収まらない。aero は、黒い板の下端に付かないよう高さも抑える
function fitsTwoLines(el, size) {
  const max = Math.min(size * 1.15 * 2 + 1, aero ? 62 : Infinity);
  return el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().height <= max;
}

function fitClass() {
  const el = $("class"), fits = classLines === 2 ? fitsTwoLines : fitsOneLine;
  if (el.classList.contains("none")) {  // 「—」や NO DATA は CSS の大きさのまま
    el.style.fontSize = "";
    setDots(el, classText);
    return;
  }
  for (const size of classSizes) {
    el.style.fontSize = size + "px";
    setDots(el, classText);
    if (fits(el, size)) break;
  }
}

// ── エンブレム ──
// djclass_emblems/{ランク}.png を読み込めたら出す。無ければエンブレムの列ごと消して、クラス名を横いっぱいに

let emblemTier;  // 今のランク（まだ 1 回も決めていなければ undefined）

function showEmblem(src) {
  const img = $("emblem");
  if (src) img.src = src;
  img.classList.toggle("ok", !!src);
  document.body.classList.toggle("no-emblem", !src);
  fitClass();  // クラス名の幅が変わる
}

function setEmblem(tier) {
  if (!opt.emblem) tier = null;
  if (tier === emblemTier) return;
  emblemTier = tier;
  if (!tier) {
    showEmblem(null);
    return;
  }
  const src = "/emblem/" + tier + ".png";
  const pre = new Image();
  pre.onload = () => { if (emblemTier === tier) showEmblem(src); };
  pre.onerror = () => { if (emblemTier === tier) showEmblem(null); };
  pre.src = src;
}

// ── DJ POWER ──

// 整数部分と小数部分（.5432）に分けて出す。小数部分は CSS（.frac）で小さく暗くする
function setPower(v) {
  const box = $("power-value"), num = document.createElement("span");
  const [int, dec] = typeof v === "number" ? fmtPower(v).split(".") : ["—"];
  box.replaceChildren(num);
  setDots(num, int);
  if (dec) {
    const frac = document.createElement("span");
    frac.className = "frac";
    num.appendChild(frac);
    setDots(frac, "." + dec);
  }
}

// ── 上がったときの演出 ──

let upKey = "", upTimer = null;

function resetUp() {
  setLabel($("tag"), "DJ CLASS");
  $("tag").classList.remove("up");
  $("gain").classList.remove("show");
}

// DJ CLASS が上がったらタグを CLASS UP! に（色が変わって揺れる）、DJ POWER が上がったら右上に +差分。
// ブリッジがつけた changed_ms から UP_MS のあいだだけ。同じ変化（ボタン数と changed_ms が同じ）ではやり直さない
function showUp(mode, d) {
  const key = mode + "|" + (d && d.changed_ms || "");
  if (key === upKey) return;
  upKey = key;
  clearTimeout(upTimer);
  resetUp();
  const left = d && d.changed_ms ? d.changed_ms + UP_MS - Date.now() : 0;
  if (left <= 0) return;

  const diff = typeof d.power_conversion === "number" && typeof d.prev_power_conversion === "number"
    ? d.power_conversion - d.prev_power_conversion : null;
  // クラスが変わっても、DJ POWER が下がっていれば（記録の削除など）CLASS UP! にしない
  const classUp = d.prev_class && d.dj_class && d.prev_class !== d.dj_class && !(diff !== null && diff < 0);
  if (!classUp && !(diff > 0)) return;  // 下がったとき（記録の削除など）は何も出さない
  if (classUp) {
    setLabel($("tag"), "CLASS UP!");
    $("tag").classList.add("up");
  }
  if (diff > 0) {
    setLabel($("gain"), "+" + fmtPower(diff));
    $("gain").classList.add("show");
  }
  upTimer = setTimeout(resetUp, left);
}

// ── 全体 ──

// 出すランクが無いとき。text は DJ CLASS の代わりに出す文字
function renderEmpty(mode, status, text) {
  setStatus(status);
  classText = text;
  $("class").classList.add("none");
  delete $("class").dataset.tier;
  setEmblem(null);
  setPower(null);
  fitClass();
  showUp(mode, null);
}

// d は V-Archive から取れた値（dj_class が無くて no_data なら、このボタン数の DJ CLASS が無い）
function renderClass(mode, d) {
  const el = $("class");
  setStatus("");
  classText = d.dj_class || "NO DATA";
  el.classList.toggle("none", !d.dj_class);
  // ランク（ブリッジが DJ CLASS の名前から決めた tier）ごとの文字色とエンブレム
  const tier = d.dj_class && d.tier ? d.tier : null;
  if (COLORS && tier) el.dataset.tier = tier; else delete el.dataset.tier;
  setEmblem(tier);
  setPower(d.power_conversion);
  fitClass();
  showUp(mode, d);
}

function render(st) {
  const dc = st.dj_class || {};
  const mode = opt.mode || dc.mode || "";
  const d = (dc.modes || {})[mode];
  setLabel($("mode"), mode);
  paint($("mode"), "mode", mode);

  if (!dc.enabled) return renderEmpty("", "varchive.json に nickname を書いて、ブリッジを再起動してください", "—");
  if (!mode) return renderEmpty("", "ボタン数を検出待ち（選曲画面で曲を選んでください）", "—");
  if (lastMode && mode !== lastMode) restart($("body"));
  lastMode = mode;
  if (d && (d.dj_class || d.no_data)) renderClass(mode, d);
  else if (d && d.error) renderEmpty(mode, "V-Archive から取得できません（" + d.error + "）", "—");
  else renderEmpty(mode, "V-Archive から取得中", "取得中…");
}

// 各 HTML から呼ぶ。lines は DJ CLASS を何行まで折り返すか（1 か 2）、sizes はその文字の大きさの一覧（common.js の pickSizes を参照）
function startDjClass({ lines, sizes }) {
  setupTheme(LIME);
  classLines = lines;
  classSizes = pickSizes(sizes);
  if (!isOn("power")) document.body.classList.add("no-power");
  onFontsReady(fitClass);
  startPage(render);
}
