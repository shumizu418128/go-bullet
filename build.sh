#!/bin/sh
# Rust の計算を WebAssembly に変換し、決まりごとの一覧を書き出す。core/ を変えたら動かす
set -e
cd "$(dirname "$0")"
(cd core && cargo build --release --target wasm32-unknown-unknown)
cp core/target/wasm32-unknown-unknown/release/go_bullet_core.wasm site/core.wasm
node tools/info.mjs > site/go_bullet/core.json
