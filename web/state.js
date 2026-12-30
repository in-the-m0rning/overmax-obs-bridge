// ブリッジの状態を受け取り、変わったときだけ render を呼ぶ（すべての HTML で共通）
//   render(st) … st は /state.json の内容
//   lost()     … ブリッジにつながらないとき
//   poll       … WebSocket を使えないあいだ、状態を確認する間隔（ミリ秒）
// 普段は WebSocket（/ws）で、状態が変わるとすぐに届く。つながるまでと切れたあいだは、/state.json を poll ごとに確認する
function watchState({ poll, render, lost }) {
  const RETRY_MS = 3000;  // WebSocket につなげなかったとき、次に試すまでの時間
  let lastVersion = -1, live = false, polling = false, socket = null, nextTry = 0;
  let web = null;  // このページを読み込んだときの、HTML・CSS・JS の版

  function show(st) {
    // OBS のソースは、更新するまで古いページのまま動き続ける。ブリッジが新しくなって中身が変わっていたら、ページごと読み直す
    if (web === null) web = st.web_version;
    if (st.web_version !== web) {
      location.reload();
      return;
    }
    if (st.version === lastVersion) return;
    lastVersion = st.version;
    render(st);
  }

  function connect() {
    if (socket || Date.now() < nextTry) return;
    socket = new WebSocket("ws://" + location.host + "/ws");
    socket.onmessage = e => {
      live = true;  // 届き始めたら確認をやめる
      show(JSON.parse(e.data));
    };
    socket.onclose = () => {
      socket = null;
      live = false;
      lastVersion = -1;  // ブリッジを起動し直すと version は最初に戻る
      nextTry = Date.now() + RETRY_MS;
      startPolling();
    };
  }

  async function startPolling() {
    if (polling) return;
    polling = true;
    while (!live) {
      try {
        const res = await fetch("/state.json", { cache: "no-store" });
        const st = await res.json();
        if (live) break;  // 待っているあいだに WebSocket で新しい状態が届いた
        show(st);
        connect();
      } catch (e) {
        if (live) break;
        lastVersion = -1;
        lost();
      }
      await new Promise(done => setTimeout(done, poll));
    }
    polling = false;
  }

  startPolling();
}
