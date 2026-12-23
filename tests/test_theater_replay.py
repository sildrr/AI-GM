"""Only presentation data is required to replay a recording."""

import gzip
import json
import sqlite3
import subprocess
import zlib

from scripts.theater.replay import STAGE, read_frames, render


def test_frame_source_and_portable_page(tmp_path):
    frames = [
        dict(
            version=1,
            revision=i,
            party=[],
            scene=1,
            events=[dict(kind="narration", actor="DM", text="</script>台词")],
        )
        for i in [2, 9]
    ]
    with sqlite3.connect(tmp_path / "game.sqlite3") as db:
        db.execute("create table frames (revision integer, payload blob)")
        db.execute("create table rooms (data text)")
        db.execute("insert into rooms values ('hidden-context')")
        for f in frames:
            db.execute(
                "insert into frames values (?, ?)",
                (f["revision"], zlib.compress(json.dumps(f).encode())),
            )
    path = tmp_path / "frames.jsonl.gz"
    with gzip.open(path, "wt") as file:
        file.writelines(json.dumps(f) + "\n" for f in frames)
    assert read_frames(path) == read_frames(tmp_path) == frames
    assert read_frames(tmp_path, 2) == frames[1:]
    html = render(frames)
    assert "hidden-context" not in html and "</script>台词" not in html
    assert "data:image/webp;base64," in html and '"live":false' in html


def test_timeline():
    js = (STAGE / "timeline.js").read_text()
    subprocess.run(
        ["node"],
        input=js + r"""
const assert = require('node:assert/strict')
const frames = [
  {revision:1,scene:2,party:[],cast:{dm:'GPT'},events:[
    {kind:'rule_choice',text:'忽略建卡'},
    {actor:'DM',round:1,kind:'narration',text:'“快跑！”羊叫了。'},
    {kind:'world_fact',text:'内部资料'},
    {kind:'rules',operation:'exploration_ruling',text:'内部资料'},
    {actor:'米拉',kind:'rules',operation:'check',result:{rolls:[[9]]},text:'总计 19'}]},
  {revision:3,scene:2,party:[],battle:{active:true,state:{creatures:{a:{name:'米拉',hp:10}}},
    events:[{kind:'roll',actor_id:'a',sides:20,value:16}]}},
  {revision:4,scene:2,party:[],events:[{kind:'action',text:'我来。'}]},
  {revision:5,scene:2,party:[],battle:{active:false,state:{creatures:{a:{name:'米拉',hp:3}}},events:[]},
    events:[{kind:'battle_end',text:'胜利'}]},
  {revision:7,scene:3,party:[],events:[{kind:'narration',text:'散场。'}]}]
const cues=timeline(frames)
assert.equal(cues.length,7)
assert.equal(cues[0].line,'“快跑！”')
assert.equal(cues[0].scene,1)
assert.match(cues[2].line,/9.*19/)
assert.equal(cues[3].battleStart,true)
assert.match(cues[3].line,/D20 → 16/)
assert.equal(cues[6].board,null)
assert.equal(cues[5].board.state.creatures.a.hp,3)
assert.equal(cues[4].board.state.creatures.a.hp,10)
assert.deepEqual(cues,timeline(frames))
const normal=retime(cues,7,1)
assert.equal(retime(cues,7,4),normal/4)
const srt=subtitles(cues)
for(const [i,c] of cues.entries()){
  assert.equal(c.start,cues[i-1]?.end||0)
  assert(srt.includes(stamp(c.start)+' --> '+stamp(c.end)))
}
assert.equal(stamp(3602003),'01:00:02,003')
assert(!srt.includes('忽略建卡'))
""",
        text=True,
        check=True,
    )


def test_director_cues_and_treehouse():
    from scripts.theater.showcase import frames

    sample = frames()
    assert sample[0]["battle"]["state"]["terrain"]["stair_edges"]
    assert sample[0]["battle"]["state"]["creatures"]["mage"]["name"] == "诺克"
    assert (
        sample[-1]["battle"]["state"]["creatures"]["mage"]["name"] == "变形失控的肉团"
    )
    js = (STAGE / "timeline.js").read_text()
    subprocess.run(
        ["node"],
        input=js + "\nconst demo=" + json.dumps(sample) + r"""
const assert = require('node:assert/strict')
const event={kind:"narration",actor:"DM",text:"树屋平台。\n\n“听见了！”",npc_lines:[{line:2,name:"白羊",art_key:"ram"}]}
const f={revision:1,scene:1,party:[{name:"米拉",companion_id:"claude",id:"a",sheet:{class_id:"cleric"}}],
  events:[event,{kind:"action",actor:"米拉",character_id:"a",text:"我上前。“小心！”"}],chat:[{name:"米拉",text:"桌外吐槽"}]}
const cues=timeline([f])
assert.equal(cues[0].background,"treehouse")
assert.equal(cues[1].portrait,"npc-ram")
assert.equal(cues[2].kind,"action")
assert.equal(cues[3].kind,"speech")
assert.equal(cues[3].emotion,3)
assert.deepEqual(cues[3].ensemble,["claude-cleric","npc-ram"])
assert.equal(timeline([f],true).length,cues.length+1)
const lines=timeline(demo).map(c=>c.line).join("/")
assert.match(lines,/移动 3 格/)
assert.match(lines,/猿猴守卫 · 豁免 9 失败/)
""",
        text=True,
        check=True,
    )


def test_optional_illustration_uses_cache(tmp_path, monkeypatch):
    import asyncio
    from scripts.theater import illustrate

    async def request(*args):
        return b"test", "png"

    monkeypatch.setattr(illustrate.scene_art, "request_image", request)
    monkeypatch.setattr(
        illustrate,
        "read_source",
        lambda *args: ({"local-gpt-image": {"model": "demo"}}, None),
    )
    monkeypatch.setattr(
        illustrate,
        "read_frames",
        lambda path: [
            dict(scene=2, events=[dict(kind="narration", round=1, text="林间空地")])
        ],
    )
    path = asyncio.run(illustrate.illustrate(tmp_path, 1, None))
    assert path.read_bytes() == b"test"
    monkeypatch.setattr(illustrate, "read_source", None)
    assert asyncio.run(illustrate.illustrate(tmp_path, 1, None)) == path


def test_speaker_expressions():
    js = (STAGE / "timeline.js").read_text()
    subprocess.run(
        ["node"],
        input=js + r"""
const assert = require("node:assert/strict");
const party = [{id:'pc',name:'艾文',companion_id:'gemini',sheet:{class_id:'wizard'}}];
const act = text => ({kind:'action',actor:'艾文',character_id:'pc',text});
const cues=timeline([{scene:2,party,events:[
  {kind:"narration",actor:"DM",text:"镇上的石板街热闹起来。伙计把面包摆上窗台。"},
  act('我眨眨眼。“猜猜看。它会指字吗？”'),
  act('我上前。“听见了吗？小心！”'),
  act('“卷轴放低点。会认字也不一定会踮蹄。”'),
  act('我走向柜台。'),
  {kind:'story_power',actor:'艾文',character_id:'pc',text:'艾文 尝试使用法师之手：我施放法师之手。笑嘻嘻地看着小羊。'},
]}]);
assert.equal(cues[0].background,'street');
assert.deepEqual(cues.filter(c=>c.person).map(c=>c.emotion),[5,5,5,3,3,3,5,5,-1,0,0]);
assert.equal(cues.at(-1).spell,'法师之手');
assert.deepEqual(cues.at(-1).ensemble,['gemini-wizard']);
assert.equal(emotion("我施放法师之手。"),-1);
assert.equal(emotion("我挡在门口，温声问他。"),-1);
assert.equal(emotion("真放心跟这闷罐子走？"),3);
assert.equal(emotion('脸红了，笑出声。'),8);
assert.deepEqual(sentences("“这羊……是来找你们的？”"),["“这羊……","是来找你们的？”"]);
assert.deepEqual(sentences("“什么？！别动！”"),["“什么？！","别动！”"]);
""",
        text=True,
        check=True,
    )
