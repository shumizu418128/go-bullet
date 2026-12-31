// pnpm 以外(npm、bun、yarn)でのインストールを止める
if (!(process.env.npm_config_user_agent ?? "").startsWith("pnpm/")) {
  console.error("このプロジェクトでは pnpm を使ってください: pnpm install");
  process.exit(1);
}
