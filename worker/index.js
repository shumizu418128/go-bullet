// 赤への指示を Jev(TypeSafe AI)へ中継する。Jev のキーをブラウザに渡さないために置く(Cloudflare Workers で動く)。
// site/ にあるファイルは Cloudflare が直接配り、ここには来ない
import { DurableObject } from "cloudflare:workers";

const URL_JEV = "https://api.typesafe.ai/v1/systemone";
const MODEL = "jev-latest";
const LETTERS = 200; // 指示の長さの上限。go_bullet/orders.py の LETTERS と同じ

// つまみごとの、Jev に聞くこと、減らす側の言い方、増やす側の言い方
const DIALS = {
  wide: ["5人の並び方", "味方どうしで固まる、まとまる、離れない", "味方どうしで広がる、散らばる、間隔を空ける"],
  hold: ["中央の拠点への居座り方", "拠点から出る、拠点にこだわらない", "拠点に入って守る、拠点を固める"],
  push: ["前へ出る強さ", "攻めない、突っ込まない、慎重に待つ", "攻める、突っ込む、前へ出る"],
  flank: ["敵の横や裏へ回る動き", "回り道をしない、正面から行く", "横や裏へ回り込む、挟み撃ちにする"],
  retreat: ["危ないときに下がるか", "下がらずに粘る、逃げない", "危なければ早めに下がる、隠れる、命を大事にする"],
};

// つまみ1つにつき2問。どちらへどれだけ動かすかと、指示がそれを直接言っているか。
// 1問目だけだと、「広がれ」で攻めも強くなるように、言っていないことまで連想で動いてしまう
export function questions() {
  const out = {};
  for (const [key, [ask, less, more]] of Object.entries(DIALS)) {
    out[key] = {
      type: "score",
      instructions: `\`order\` は、5人対5人の撃ち合いで監督が味方に出した指示。「${ask}」について、指示の言葉そのものが何を言っているか。ほかの内容からの連想や推測は含めない。`,
      criteria: [
        `最優先や徹底など強い言い方で、次のどれかを直接言っている: ${less}`,
        `ふつうの言い方や控えめな言い方で、次のどれかを直接言っている: ${less}`,
        `「${ask}」を直接は言っていない。別のことを言っていて、そこから連想できるだけの場合もここに入る`,
        `ふつうの言い方や控えめな言い方で、次のどれかを直接言っている: ${more}`,
        `最優先や徹底など強い言い方で、次のどれかを直接言っている: ${more}`,
      ],
    };
    out[`${key}_said`] = {
      type: "score",
      instructions: `\`order\` は、撃ち合いの試合で監督が味方に出した指示。指示の言葉は「${ask}」を直接言っているか。`,
      criteria: ["直接は言っていない。別のことを言っているか、連想できるだけ", `直接言っている。たとえば: ${less}、${more}`],
    };
  }
  return out;
}

// 1日に Jev へ送った回数を数える。世界に1つだけ置き、全員の合計で止める
export class Budget extends DurableObject {
  async take(limit) {
    const day = new Date().toISOString().slice(0, 10);
    const old = await this.ctx.storage.get("used");
    const n = old?.day === day ? old.n : 0;
    if (n >= limit) return false;
    await this.ctx.storage.put("used", { day, n: n + 1 });
    return true;
  }
}

const reply = (status, value) => Response.json(value, { status, headers: { "Cache-Control": "no-store" } });
const refuse = (status, error) => reply(status, { error });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname !== "/api/order") return refuse(404, "見つかりません");
    if (request.method !== "POST") return refuse(405, "POSTで送ってください");
    if (request.headers.get("Origin") !== url.origin) return refuse(403, "許可されていない接続元です"); // ほかのサイトのページから使わせない
    if (Number(request.headers.get("Content-Length") ?? 0) > 5000) return refuse(413, "大きすぎます");
    let text;
    try {
      text = (await request.json()).text;
    } catch {}
    if (typeof text !== "string" || !(text = text.trim().split(/\s+/).join(" ").slice(0, LETTERS))) return refuse(400, "指示が空です");
    if (!env.TYPESAFE_API_KEY) return refuse(503, "サーバーにAPIキーがありません");
    const who = request.headers.get("CF-Connecting-IP") ?? "";
    if (!(await env.PER_USER.limit({ key: who })).success) return refuse(429, "指示が続いています。1分ほど待ってください");
    if (!(await env.BUDGET.getByName("all").take(Number(env.DAILY)))) return refuse(429, "今日の指示の回数が上限に達しました。明日また使えます");
    try {
      const r = await fetch(URL_JEV, {
        method: "POST",
        headers: { Authorization: `Bearer ${env.TYPESAFE_API_KEY}`, "Content-Type": "application/json", "User-Agent": "go-bullet" },
        body: JSON.stringify({ model: MODEL, state: { order: text }, questions: questions() }),
        signal: AbortSignal.timeout(10_000),
      });
      if (!r.ok) {
        console.error("Jev", r.status);
        return refuse(502, r.status === 429 ? "サーバーが混み合っています。少し待ってください" : "今は指示を使えません");
      }
      const { answers } = await r.json();
      return reply(200, { scores: Object.fromEntries(Object.keys(questions()).map((k) => [k, answers[k].score])) });
    } catch (e) {
      console.error("Jev", e?.name);
      return refuse(502, "サーバーに繋がりません");
    }
  },
};
