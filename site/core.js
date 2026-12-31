// WebAssembly の計算を呼ぶ。裏で動く Web Worker として使うほか、tools/ と tests/ からも読み込む
async function load(bytes) {
  const { exports: x } = (await WebAssembly.instantiate(bytes, {})).instance;
  // 要求(JSON の文字列)を渡し、答え(JSON の文字列)を受け取る。メモリの受け渡しの決まりは core/src/lib.rs の go_bullet_call にある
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

if (typeof WorkerGlobalScope !== "undefined") {
  const core = fetch("core.wasm").then((r) => r.arrayBuffer()).then(load);
  onmessage = async (e) => {
    try {
      postMessage((await core)(e.data));
    } catch (err) {
      postMessage(JSON.stringify({ error: `計算に失敗しました: ${err}` }));
    }
  };
} else {
  globalThis.load = load;
}
