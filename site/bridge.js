// ブラウザの機能(裏での計算、保存、読み上げ、入力欄、指示の中継)を、Pyxel の Python から使うための橋渡し。
// Python の js.go_bullet から見えるように window に置く
window.go_bullet = (() => {
  // ---------- 裏での計算 ----------
  // 計算は画面を止めないよう、Web Worker(裏で動くスレッド)に分けて行う。画面と音のために、CPUコアの半分は空けておく
  const CHUNK = 2; // 1度に頼む練習試合の数。少ないほど、観戦する試合の計算が早く割り込める
  const idle = [], queue = [];
  function add() {
    const w = new Worker("core.js");
    idle.push(w);
  }
  for (let i = Math.max(1, Math.min(3, Math.floor((navigator.hardwareConcurrency || 4) / 2))); i > 0; i--) add();

  function pump() {
    while (idle.length && queue.length) {
      const w = idle.pop(), { text, resolve } = queue.shift();
      w.onmessage = (e) => {
        idle.push(w);
        resolve(e.data);
        pump();
      };
      w.onerror = () => {
        w.terminate();
        add();
        resolve('{"error":"計算に失敗しました"}');
        pump();
      };
      w.postMessage(text);
    }
  }
  const ask = (text, first) => new Promise((resolve) => {
    queue[first ? "unshift" : "push"]({ text, resolve });
    pump();
  });
  // 観戦する試合は先に計算し、練習試合は小分けにして配る
  async function core(text) {
    const q = JSON.parse(text);
    if (q.op !== "scores") return ask(text, true);
    const parts = [];
    for (let i = 0; i < q.jobs.length; i += CHUNK) parts.push(ask(JSON.stringify({ ...q, jobs: q.jobs.slice(i, i + CHUNK) })));
    const out = (await Promise.all(parts)).map((x) => JSON.parse(x));
    return JSON.stringify(out.find((x) => x.error) ?? out.flat());
  }

  // ---------- 保存 ----------
  // 設定は localStorage、リプレイは大きいので IndexedDB に圧縮して置く
  const CHOICE = "go-bullet.choice", KEEP = 60;
  let opening = null;
  const wait = (r) => new Promise((ok, ng) => ((r.onsuccess = () => ok(r.result)), (r.onerror = () => ng(r.error))));
  function open() {
    if (!opening) {
      const r = indexedDB.open("go-bullet", 1);
      r.onupgradeneeded = () => ["metas", "recs"].forEach((s) => r.result.createObjectStore(s));
      opening = wait(r);
      opening.catch(() => (opening = null));
    }
    return opening;
  }
  const store = async (name, mode) => (await open()).transaction(name, mode).objectStore(name);
  function choice() {
    try {
      return localStorage.getItem(CHOICE) ?? "";
    } catch {
      return "";
    }
  }
  function choose(text) {
    try {
      localStorage.setItem(CHOICE, text);
    } catch {} // 保存できないブラウザでは、毎回最初の設定から始まる
  }
  async function save(id, meta, rec) {
    const blob = await new Response(new Blob([rec]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer();
    const t = (await open()).transaction(["metas", "recs"], "readwrite"), metas = t.objectStore("metas"), recs = t.objectStore("recs");
    metas.put(meta, id);
    recs.put(blob, id);
    // id は日時で始まるので、名前の順に並べると古い順になる
    const ids = await wait(metas.getAllKeys());
    for (const old of ids.slice(0, -KEEP)) metas.delete(old), recs.delete(old);
    await new Promise((ok, ng) => ((t.oncomplete = ok), (t.onabort = () => ng(t.error))));
  }
  const list = async () => `[${(await wait((await store("metas", "readonly")).getAll())).reverse().join(",")}]`;
  async function replay(id) {
    const blob = await wait((await store("recs", "readonly")).get(id));
    return blob ? new Response(new Blob([blob]).stream().pipeThrough(new DecompressionStream("gzip"))).text() : "";
  }

  // ---------- 読み上げ ----------
  // 実況に合う声。前にあるほど優先する
  const LIKED = ["Kyoko", "Otoya", "Hattori", "Keita", "Ichiro"];
  // 元の版で使っていた Reed と、その仲間の声。ブラウザからは速さを変えられず、次の文に間に合わないので、ほかに声がないときだけ使う
  const FIXED = /^(Reed|Eddy|Rocko|Flo|Sandy|Shelley|Grandma|Grandpa)\b/;
  const PACE = 2; // 声の速さ。標準の何倍か。元の版の say -r 350 と同じ
  function voice() {
    const ja = speechSynthesis.getVoices().filter((v) => v.lang.replace("_", "-").startsWith("ja"));
    const local = ja.filter((v) => v.localService); // 文章を外へ送らない声を優先する
    return LIKED.map((n) => local.find((v) => v.name.includes(n))).find(Boolean) ?? local.find((v) => !FIXED.test(v.name)) ?? local[0] ?? ja[0] ?? null;
  }
  globalThis.speechSynthesis?.getVoices(); // 声の一覧は、1度頼んでおかないと届かない
  const speaks = () => !!globalThis.speechSynthesis && !!voice();
  function hush() {
    globalThis.speechSynthesis?.cancel();
  }
  function say(text, rate) {
    hush();
    if (!speaks()) return;
    const u = new SpeechSynthesisUtterance(text);
    u.voice = voice();
    u.lang = "ja-JP";
    u.rate = PACE * rate;
    speechSynthesis.speak(u);
  }

  // ---------- 赤への指示 ----------
  async function jev(text) {
    try {
      const r = await fetch("api/order", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
      return (r.headers.get("Content-Type") ?? "").includes("json") ? await r.text() : '{"error":"この公開先では、指示を使えません"}';
    } catch {
      return '{"error":"サーバーに繋がりません"}';
    }
  }
  // 赤への指示を書く欄。日本語の変換が要るので、Pyxel ではなくブラウザの入力欄を使う。閉じるまで order は空
  let order = "";
  function written() {
    const v = order;
    order = "";
    return v;
  }
  function write() {
    const box = document.createElement("dialog");
    box.id = "order";
    box.innerHTML = `<form method="dialog"><h1>赤への指示</h1>
      <input name="text" maxlength="200" autocomplete="off" placeholder="例: 横から回り込め。危なくなったら無理せず下がれ">
      <footer><button type="button" name="reset">リセット</button><span></span><button type="button" name="cancel">閉じる</button><button class="go">送信</button></footer></form>`;
    const form = box.firstChild, text = form.elements.text;
    // ゲームの操作(Space で停止など)に、書いている文字を渡さない
    for (const e of ["keydown", "keyup", "keypress", "mousedown", "mouseup", "pointerdown", "pointerup", "touchstart", "touchend", "wheel"]) box.addEventListener(e, (v) => v.stopPropagation());
    form.elements.cancel.onclick = () => box.close();
    let sent = {};
    form.elements.reset.onclick = () => { sent = { reset: true }; box.close(); };
    form.onsubmit = () => text.value.trim() && (sent = { text: text.value.trim() });
    box.onclose = () => {
      order = JSON.stringify(sent);
      box.remove();
      document.querySelector("canvas")?.focus();
    };
    document.body.append(box);
    box.showModal();
    text.focus();
  }
  return { core, choice, choose, save, list, replay, speaks, say, hush, jev, write, written };
})();
