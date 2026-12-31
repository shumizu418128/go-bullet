// 標準入力の要求に、WebAssembly で答える(tests/test_core.py が使う)
import { readFileSync } from "node:fs";
import "../site/core.js";

const call = await load(readFileSync(new URL("../site/core.wasm", import.meta.url)));
console.log(call(readFileSync(0, "utf8")));
