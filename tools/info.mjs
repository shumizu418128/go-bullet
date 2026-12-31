// マップや戦法の一覧を、WebAssembly から JSON で書き出す(build.sh が使う)
import { readFileSync } from "node:fs";
import "../site/core.js";

const call = await load(readFileSync(new URL("../site/core.wasm", import.meta.url)));
console.log(call('{"op":"info"}'));
