"""Rust で書いた試合の計算が、以前の版と完全に一致するか。"""

import asyncio
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ROOT, job_of, native, play
from go_bullet import games


def test_maps(golden):
    assert len(golden["maps"]) == 20
    for old, new in zip(golden["maps"], games.MAPS, strict=True):
        assert new["cells"] == old["cells"], old["id"]
        assert [new[k] for k in ("id", "name", "note", "radius")] == [old[k] for k in ("id", "name", "note", "radius")]
        assert [[list(p) for p in side] for side in new["spawns"]] == [old["west"], old["east"]]


@pytest.mark.parametrize("n", range(40))
def test_game(golden, played, n):
    old, new = golden["games"][n], played[n]
    # 0.5秒ごとの全選手の位置・体力・行動。記録は0.01単位に丸めてある
    def r2(v):
        return int(v * 100 + (0.5 if v >= 0 else -0.5)) / 100

    for i, row in enumerate(old["track"]):
        frame = new["frames"][(i + 1) * 5]
        for who, (a, b) in enumerate(zip(row, frame[5], strict=True)):
            t = f"{old['mapId']} {frame[0]}秒 選手{who}"
            assert (b[0], b[1]) == pytest.approx((r2(a[0]), r2(a[1])), abs=0.0101), t
            assert (b[3], b[4]) == (a[3], a[5]), t
    kills = [(e[1], e[2], e[3], e[4], e[5]) for e in new["events"] if e[0] == "kill"]
    assert kills == [(e["t"], e["killer"], e["victim"], e.get("close", False), e.get("head", False)) for e in old["events"] if e["type"] == "kill"]
    assert [(e[1], e[2]) for e in new["events"] if e[0] == "zone"] == [(e["t"], e["state"]) for e in old["events"] if e["type"] == "zone"]
    assert new["result"] == [old["result"]["winner"], old["result"]["reason"]]
    assert (new["t"], new["control"], len(new["frames"])) == (old["result"]["t"], old["control"], old["frames"])
    assert [s[1] for s in new["scores"]] == [pytest.approx(o, abs=1e-12) for o in old["outcome"]]
    assert [a for s in new["scores"] for a in s[2]] == old["acts"]
    last, frame = old["lastFrame"], new["frames"][-1]
    assert [frame[1], frame[2], frame[3]] == [last["g"], last["c"], last["z"]]
    for a, b in zip(last["p"], frame[5], strict=True):
        assert b[:4] == [a["x"], a["y"], a["d"], a["hp"]]
        assert b[7] == a["v"] and [k[0] for k in b[8]] == [k[0] for k in a["k"]]
    assert len(new["bold"]) == old["decisions"]


def test_info():
    """画面に配る一覧(core.json)が、今の Rust のコードから書き出したものか。違うなら build.sh を動かす。"""
    assert json.loads(native('{"op":"info"}')) == games.INFO
    assert [games.control_to_win(n) for n in (0, 1, None)] == [10, 20, 20]


def test_many(golden, played):
    """まとめて計算しても、1試合ずつの計算と同じ成績になる。"""
    many = asyncio.run(games.play_many([job_of(golden, g) for g in golden["games"]]))
    assert [list(map(list, m)) for m in many] == [p["scores"] for p in played]


def test_bad_input():
    for bad in [([0.0], None, "maze"), (None, None, "nowhere")]:
        with pytest.raises(ValueError):
            play(games.Game(*bad, 1, False))


def test_wasm():
    """画面で動く WebAssembly が、ネイティブと同じような試合をする。最後の1桁の丸めが違うので、1試合ごとには一致しない。"""
    ask = json.dumps(sample())
    with ThreadPoolExecutor() as pool:  # 時間がかかるので、2つを同時に動かす
        wasm = pool.submit(subprocess.run, ["node", ROOT / "tests/wasm.mjs"], capture_output=True, text=True, check=True, input=ask)
        mine = json.loads(native(ask))
        out = json.loads(wasm.result().stdout)
    n = len(mine)
    assert n == len(out) == 400
    for k in range(3):  # 勝つ力、連携、陣取りの平均
        a, b = (sum(r[0][1][k] for r in x) / n for x in (mine, out))
        assert a == pytest.approx(b, abs=0.07), k


def sample():
    from go_bullet.policy import extend

    teams = [extend(t["genes"]) for t in json.loads((ROOT / "site/go_bullet/evolution.json").read_text(encoding="utf-8"))["front"]]
    jobs = [(i % 3, (i + 1) % 3, games.MAPS[i % 20]["id"], i, False, 60, games.Game._field_defaults["off"], (None, 1, 0)[i % 3], (0, 1, 2, 1, 1) * 2) for i in range(400)]
    return {"op": "scores", "teams": teams, "jobs": jobs}
