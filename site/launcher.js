// Pyxel Web Launcher 用の橋渡し。bridge.js が無いページで、main.py が読み込む。
// 計算用の Worker と wasm は、起動 URL の GitHub から取る。赤への指示は、この公開先では使えない
window.go_bullet = (() => {
  const CHUNK = 2;
  const idle = [], queue = [];
  const WORKER = `
    let call;
    async function load(bytes) {
      const { exports: x } = (await WebAssembly.instantiate(bytes, {})).instance;
      return (text) => {
        const ask = new TextEncoder().encode(text), at = x.go_bullet_alloc(ask.length);
        new Uint8Array(x.memory.buffer, at, ask.length).set(ask);
        const out = x.go_bullet_call(at, ask.length);
        const size = new DataView(x.memory.buffer).getUint32(out, true);
        const reply = new TextDecoder().decode(new Uint8Array(x.memory.buffer, out + 4, size));
        x.go_bullet_free(out);
        return reply;
      };
    }
    onmessage = async (e) => {
      try {
        if (e.data && e.data.wasm) {
          call = await load(e.data.wasm);
          postMessage("ready");
          return;
        }
        postMessage(call(e.data));
      } catch (err) {
        postMessage(JSON.stringify({ error: "計算に失敗しました: " + err }));
      }
    };
  `;

  async function locate() {
    const run = new URL(location.href).searchParams.get("run") ?? "";
    const tail = "/site/main";
    if (!run.endsWith(tail)) throw new Error("起動URLを読めません");
    const parts = run.slice(0, -tail.length).split("/");
    const user = parts[0], repo = parts[1], ref = parts.slice(2).join("/");
    let id = ref;
    try {
      const res = await fetch("https://api.github.com/repos/" + user + "/" + repo + "/commits/" + encodeURIComponent(ref), {
        headers: { Accept: "application/vnd.github.sha" },
        cache: "no-cache",
      });
      if (res.ok) {
        const sha = (await res.text()).trim();
        if (/^[0-9a-f]{40}$/i.test(sha)) id = sha;
      }
    } catch {}
    return "https://cdn.jsdelivr.net/gh/" + user + "/" + repo + "@" + id + "/site";
  }

  const ready = (async () => {
    const base = await locate();
    const wasm = await fetch(base + "/core.wasm").then((r) => {
      if (!r.ok) throw new Error("core.wasm を読めません");
      return r.arrayBuffer();
    });
    const count = Math.max(1, Math.min(3, Math.floor((navigator.hardwareConcurrency || 4) / 2)));
    const url = URL.createObjectURL(new Blob([WORKER], { type: "text/javascript" }));
    await Promise.all(Array.from({ length: count }, () => new Promise((ok, ng) => {
      const w = new Worker(url);
      w.onmessage = (e) => {
        if (e.data !== "ready") {
          ng(new Error("計算の準備に失敗しました"));
          return;
        }
        idle.push(w);
        ok();
      };
      w.onerror = () => ng(new Error("計算の準備に失敗しました"));
      w.postMessage({ wasm: wasm.slice(0) });
    })));
    pump();
  })();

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
        resolve('{"error":"計算に失敗しました"}');
        pump();
      };
      w.postMessage(text);
    }
  }

  async function ask(text, first) {
    try {
      await ready;
    } catch (err) {
      return JSON.stringify({ error: String(err.message || err) });
    }
    return new Promise((resolve) => {
      queue[first ? "unshift" : "push"]({ text, resolve });
      pump();
    });
  }

  async function core(text) {
    const q = JSON.parse(text);
    if (q.op !== "scores") return ask(text, true);
    const parts = [];
    for (let i = 0; i < q.jobs.length; i += CHUNK) parts.push(ask(JSON.stringify({ ...q, jobs: q.jobs.slice(i, i + CHUNK) }), false));
    const out = (await Promise.all(parts)).map((x) => JSON.parse(x));
    return JSON.stringify(out.find((x) => x.error) ?? out.flat());
  }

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
    } catch {}
  }
  async function save(id, meta, rec) {
    const blob = await new Response(new Blob([rec]).stream().pipeThrough(new CompressionStream("gzip"))).arrayBuffer();
    const t = (await open()).transaction(["metas", "recs"], "readwrite"), metas = t.objectStore("metas"), recs = t.objectStore("recs");
    metas.put(meta, id);
    recs.put(blob, id);
    const ids = await wait(metas.getAllKeys());
    for (const old of ids.slice(0, -KEEP)) metas.delete(old), recs.delete(old);
    await new Promise((ok, ng) => ((t.oncomplete = ok), (t.onabort = () => ng(t.error))));
  }
  const list = async () => `[${(await wait((await store("metas", "readonly")).getAll())).reverse().join(",")}]`;
  async function replay(id) {
    const blob = await wait((await store("recs", "readonly")).get(id));
    return blob ? new Response(new Blob([blob]).stream().pipeThrough(new DecompressionStream("gzip"))).text() : "";
  }

  const LIKED = ["Kyoko", "Otoya", "Hattori", "Keita", "Ichiro"];
  const FIXED = /^(Reed|Eddy|Rocko|Flo|Sandy|Shelley|Grandma|Grandpa)\b/;
  const PACE = 2;
  function voice() {
    const ja = speechSynthesis.getVoices().filter((v) => v.lang.replace("_", "-").startsWith("ja"));
    const local = ja.filter((v) => v.localService);
    return LIKED.map((n) => local.find((v) => v.name.includes(n))).find(Boolean) ?? local.find((v) => !FIXED.test(v.name)) ?? local[0] ?? ja[0] ?? null;
  }
  globalThis.speechSynthesis?.getVoices();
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

  async function jev() {
    return '{"error":"この公開先では、指示を使えません"}';
  }

  let order = "";
  function written() {
    const v = order;
    order = "";
    return v;
  }
  function write() {
    if (!document.getElementById("go-bullet-order-style")) {
      const style = document.createElement("style");
      style.id = "go-bullet-order-style";
      style.textContent = "#order{width:min(560px,90vw);padding:16px 24px;border:4px double #6468a0;border-radius:8px;background:#10101e;color:#f4f0e0;font:16px/1.5 system-ui,sans-serif}#order::backdrop{background:#0008}#order h1{margin:0 0 8px;font-size:24px;color:#f85848}#order [name=text]{width:100%;box-sizing:border-box;padding:8px;border:2px solid #6468a0;border-radius:8px;background:#1c1c34;color:#fff;font:inherit}#order footer{display:flex;gap:8px;margin-top:16px}#order footer span{flex:1}#order button{padding:8px 16px;border:1px solid #6468a0;border-radius:8px;background:#30305a;color:#f4f0e0;font:inherit}#order .go{background:#f8d040;color:#000}";
      document.head.append(style);
    }
    const box = document.createElement("dialog");
    box.id = "order";
    box.innerHTML = `<form method="dialog"><h1>赤への指示</h1>
      <input name="text" maxlength="200" autocomplete="off" placeholder="例: 横から回り込め。危なくなったら無理せず下がれ">
      <footer><button type="button" name="reset">リセット</button><span></span><button type="button" name="cancel">閉じる</button><button class="go">送信</button></footer></form>`;
    const form = box.firstChild, text = form.elements.text;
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

  document.querySelector("canvas")?.style.setProperty("cursor", "none");
  return { core, choice, choose, save, list, replay, speaks, say, hush, jev, write, written };
})();
