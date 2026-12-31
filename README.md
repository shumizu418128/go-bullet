# GO BULLET

GO BULLET は、サーバーなしで遊べる版。試合の計算、保存、読み上げは、すべて遊ぶ人のブラウザの中で行う。

## 使い方

```sh
pnpm install          # 最初の1回だけ。pnpm 以外では止まる
pnpm dev              # http://localhost:5180 で動かす。終了は Ctrl+C
pnpm dev --env-file .env   # 赤への指示も試すとき。TYPESAFE_API_KEY を .env に置く
pnpm build            # core/ (Rust)を変えたら動かす。site/core.wasm と site/go_bullet/core.json を作り直す
pnpm test             # テスト。2分半ほど
```

要るもの: Node.js 22.19 以上、pnpm、uv(テスト)、Rust(`core/rust-toolchain.toml` の版が自動で入る)。

## 公開

置き場所は Cloudflare Workers の無料枠を想定している。設定は `wrangler.jsonc`。公開先は https://go-bullet.tari3.cc/ 。

```sh
pnpm wrangler login                         # Cloudflare のアカウントでログイン
pnpm run deploy                             # 公開
pnpm wrangler secret put TYPESAFE_API_KEY   # 赤への指示を使うとき。Jev のキーを登録する
```

- 指示の回数は、1人あたり1分に6回、全員の合計で1日300回まで(`wrangler.jsonc`)。遊ぶ人の指示の文章は Jev(api.typesafe.ai)へ送られる。
- `site/` だけを GitHub Pages などに置いても動く。そのときは、赤への指示だけが使えない。
- Pyxel Web Launcher でも遊べる。公開先は https://kitao.dev/pyxel/launcher/?run=shumizu418128/go-bullet/main/site/main 。こちらでも赤への指示は使えない。https://go-bullet.tari3.cc/ とは別の入口で、保存も分かれる。

## しくみ

```
画面のスレッド   site/*.py          Pyxel の画面
                 site/go_bullet/    試合の進行、持ち替え、実況
                 site/main.py       上の2つを bridge.js につなぐ
                 site/bridge.js     裏での計算、保存、読み上げ、入力欄
   ↕ JSON
裏のスレッド     site/core.js       WebAssembly を呼ぶ Web Worker(1〜3個)
                 site/core.wasm     core/ の Rust を変換したもの
   ↕ 指示を出したときだけ
Cloudflare       worker/index.js    Jev への中継。キーを隠し、回数を制限する
```

Python のパッケージ名と、ハイフンが使えない識別子は `go_bullet`。画面に出る名前は GO BULLET。

- 「ルール説明」(`site/guide.py`)の数値は `core/src/rules.rs` から受け取る。
- **学習はない。** 戦術は、進化で育てたまま変わらない。ラウンドの合間の銃の持ち替えは残した。
- 持ち替えの練習試合は、1チーム316試合。間に合わなければ、選び終えた後のラウンドで替える。
- 前回の設定とリプレイ(新しい60ラウンド分)は、ブラウザの中に保存する。ほかの端末からは見えない。
- ページを読み込み直すと、途中の試合は消える。
- 声はブラウザの読み上げ機能を使う。速さは2倍速(`site/bridge.js` の `PACE`)。速さを変えられない声は使わない。日本語の声がなければ字幕だけになる。
- 距離の計算(`core/src/grid.rs` の `length`)は、ブラウザ用だけ式が違う。結果は最後の1桁しか変わらない。
- 進化のやり直しはこのリポジトリではできない。戦術は `site/go_bullet/evolution.json` に入っている。
