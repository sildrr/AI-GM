// Deterministic presentation projection. Each cue references its own committed snapshots.
function sentences(text, wrap = true) {
  const lines = String(text || "")
    .replaceAll("**", "")
    .trim()
    .split(/\n+|(?<=[。！？!?…][”」』’]?)(?![。！？!?…”」』’])/u);
  const result = [];
  for (let line of lines) {
    let chars = Array.from(line.trim());
    while (wrap && chars.length > 54) {
      let cut = 54;
      while (cut > 25 && !"，；：、 ".includes(chars[cut - 1])) cut--;
      result.push(chars.splice(0, cut > 25 ? cut : 54).join(""));
    }
    if (chars.length) result.push(chars.join(""));
  }
  return result;
}

function combatLines(b) {
  const units = b.state.creatures;
  const name = (id) => units[id]?.name || "战场";
  const rows = [];
  const actor = name(b.actor);
  // Use the resolved attack, never an unused advantage die or a widened critical range.
  let highlight = false;
  for (const e of b.events || []) {
    const who = name(e.actor_id);
    switch (e.kind) {
      case "roll":
        rows.push(who + " · D" + e.sides + " → " + e.value);
        break;
      case "initiative":
        rows.push(who + " · 先攻 " + e.total);
        break;
      case "final_hit":
        rows.push(
          who +
            " → " +
            name(e.target) +
            (e.critical ? " · 重击" : " · 命中") +
            " " +
            e.total,
        );
        if (!highlight && e.natural === 20) {
          const beats = ["抓住了转瞬即逝的空当", "出手的时机简直像提前排练过", "这一下连自己都没料到会这么准"];
          rows.push(who + beats[(b.revision || 0) % beats.length] + "！");
          highlight = true;
        }
        break;
      case "damage":
        rows.push(name(e.target) + " 受到 " + e.amount + " 点伤害");
        break;
      case "healing":
      case "heal":
        if (e.amount != null)
          rows.push(name(e.target) + " 恢复 " + e.amount + " HP");
        break;
      case "final_miss":
        rows.push(who + " → " + name(e.target) + " · 未命中");
        if (!highlight && e.natural === 1) {
          const beats = ["的气势到了，准头还在路上", "预判得很漂亮，可惜对手没照着来", "一通手忙脚乱，倒是把空气吓了一跳"];
          rows.push(who + beats[(b.revision || 0) % beats.length] + "。");
          highlight = true;
        }
        break;
      case "saving_throw":
      case "save":
        if (e.total != null)
          rows.push(
            name(e.target || e.actor_id) +
              " · 豁免 " +
              e.total +
              (e.success === true
                ? " 成功"
                : e.success === false
                  ? " 失败"
                  : ""),
          );
        break;
      case "turn_started":
        rows.push("第 " + e.round + " 轮 · " + who + " 行动");
        break;
    }
  }
  for (const e of b.events || []) {
    const u = units[e.target];
    if (e.kind === "damage" && u?.hp === 0 && u.side === "party")
      rows.push(
        u.name + (u.dead ? " · 阵亡" : u.stable ? " · 已稳定" : " · 倒地"),
      );
  }
  const steps = (b.events || []).filter((e) => e.kind === "move");
  if (steps.length)
    rows.unshift(name(steps[0].actor) + " · 移动 " + steps.length + " 格");
  if (!rows.length && b.command) {
    const cmd = b.command;
    const action = {
      "core.move": "移动",
      "core.attack": "攻击",
      "core.dodge": "闪避",
      "core.dash": "疾走",
    }[cmd.intent?.action_id];
    rows.push(
      actor +
        " · " +
        (action ||
          {
            answer: cmd.accept ? "使用可选能力" : "放弃可选能力",
            end_turn: "结束回合",
          }[cmd.op] ||
          "执行行动"),
    );
  }

  return rows;
}

function backdrop(text, previous) {
  const dusk = /黄昏|傍晚|暮色|夕阳|夜色|天黑/.test(text);
  // Change on arrival. Recounting a trip or proposing a destination is not a cut.
  if (/(?:曾经|想要|明天|等到|提到|回忆起|听说).*(?:回到|走进|抵达|进入)/.test(text)) return previous;
  if (/要不要|打算|如果|准备|想去|愿意|可以去|不如|提议|约好|[？?]|[“「]/.test(text)) return previous;
  if (/(?:回到|回了|走进|踏进|退进|进入|跨进|返回)(?:了|那家|这家)?(?:旅店|酒馆|客栈)|跨进门槛|旅店内|酒馆里/.test(text)) return "inn";
  if (/木屋架在|木台从枝叶间露出|(?:抵达|到了|来到|站在)(?:了)?(?:树屋|林中木屋|木台|梯脚)|^林中木屋$/.test(text))
    return dusk ? "sunset" : "treehouse";
  if (/送到林边|走到林边|变成林间土径|进入森林|走进树林/.test(text)) return dusk ? "twilight" : "forest";
  if (previous && /留在|转告|提到|画了|身后|之前|从前|方向|指向/.test(text)) return previous;
  if (/集市刚|集市.*开张/.test(text)) return "market";
  if (/^(?:镇上的)?石板街/.test(text)) return "street";
  if (/床.*(?:碎裂|炸开)|卧室.*(?:残骸|破碎)/.test(text)) return "wreck";
  if (/卧室|寝室|大床|床龙/.test(text)) return "bedroom";
  if (/吊桥|绳桥|树顶平台|木桥/.test(text)) return "bridge";
  if (/^树屋|巨树下|树冠之间|树上小屋映入/.test(text))
    return dusk ? "sunset" : "treehouse";
  if (/^(?:林中|森林|林间|树林|林道)|沿着林道/.test(text))
    return dusk ? "twilight" : "forest";
  if (/瓦棚|屋顶|瓦片|屋脊/.test(text)) return "roofs";
  if (/二楼|走廊|楼上/.test(text)) return "upstairs";
  if (/走进厨房|坐在酒桌|走到柜台|退进门内/.test(text)) return "inn";
  if (/^(?:侧街|街角|小巷|石板街|街道)|走上街道|来到街角/.test(text)) return dusk ? "alley" : "street";
  if (/市集|集市|摊位/.test(text)) return "market";
  return previous;
}

// Atlas cells are ordered by row, not by priority. A performance cue such
// as a wink takes precedence over a generic question mark or a spell name.
function emotion(text) {
  if (/真放心|不放心|放心得下|能放心|怎能放心/.test(text)) return 3;
  const rules = [
    [8, /脸红|红了脸|尴尬|不好意思|耳根发热|心虚/],
    [6, /哭|难过|对不起|抱歉|哽咽|垂下眼/],
    [2, /怒斥|恼火|生气|吼|闭嘴|可恶|愤怒/],
    [0, /哈哈|笑出|大笑|太好了|笑嘻嘻|忍不住笑|咯咯|噗嗤/],
    [1, /？！|！？|怎么可能|惊讶|惊呼|吃惊|吓了|什么！|瞪大/],
    [3, /小心|危险|担心|别动|害怕|糟糕|受伤了|不对劲|别是有人/],
    [-1, /轻声|温声|声音放得很轻|柔声|安抚/],
    [5, /放心|交给我|没问题|微笑|嘴角|挑眉|扬扬下巴|眨眨?眼|眨了眨眼|揶揄|猜猜|打趣|也不一定|偷笑/],
    [7, /拔(?:出|起)?(?:长|短|巨)?剑|冲锋|握紧剑柄|盯紧敌人/],
    [4, /想想|观察|判断|检查|打量|琢磨|思索|端详|辨认/],
  ];
  return rules.find(([, re]) => re.test(text))?.[0] ?? -1;
}

// Keep the same expression across subtitle breaks within an action.
// Don't inherit reactions from another player or a different event.
function directActor(cues, start) {
  const turn = cues.slice(start);
  // One pose per delivery. A question mark or the name of a spell is not an emotion.
  const face = emotion(turn.map(c => c.line).join(""));
  const close = face === 1 && turn.some(c => /惊呼|吓了一跳|瞪大/.test(c.line));
  for (const cue of turn) {
    cue.emotion = face;
    cue.close = close;
  }
}

// Mark only the DM's closing handoff. Keep cue indices stable for live replay,
// chapter navigation and the browser that renders a sparse movie score.
function markHandoff(cues, start) {
  let found = false;
  for (let i = cues.length - 1; i >= start; --i) {
    const c = cues[i];
    if (c.kind !== "narration") break;
    const parts = cues.slice(c.sentenceStart, i + 1);
    const text = parts.map(p => p.line).join("");
    if (/[“”「」]/.test(text)) break;
    const question = /[？?]$/.test(text) &&
      (/(?:你们?|大家|各位)(?:接下来|现在|这次|准备|想|会|选择|决定|要|打算|怎么|如何|是否|是|有何)|接下来怎么办|^谁来|^是先/.test(text)
        || (found && /还是/.test(text)));
    const prompt = found && /^[^，。]{1,6}，.{1,18}(?:等你开口|等你回答|等着你的答复|还站在.{1,6}|就在你面前)。$/.test(text);
    if (!question && !prompt) break;
    for (const p of parts) p.handoff = true;
    found = true;
    i = c.sentenceStart;
  }
}

function timeline(frames, withChat = false) {
  const cues = [];
  let board = null,
    cast = {},
    background = "market",
    ensemble = [];
  for (const f of frames) {
    if (f.cast) cast = f.cast;
    if (f.scene_art_key && f.scene_art_key !== cues.at(-1)?.custom) ensemble = [];
    const location = f.story_location?.location;
    if (!board && location && /(?:酒馆|客栈|旅店)(?:内|大厅)?$/.test(location)) background = "inn";
    const first = !board && !!f.battle;
    if (f.battle) {
      board = f.battle;
    }
    const add = (actor, text, kind, scene, person, npc) => {
      const portrait = npc
        ? "npc-" + (npc.art_key || npc.portrait)
        : person?.companion_id
          ? person.companion_id + "-" + person.sheet?.class_id
          : null;
      if (portrait && kind !== "chat")
        ensemble = [portrait, ...ensemble.filter((k) => k !== portrait)].slice(
          0,
          3,
        );
      for (const line of sentences(text)) {
        cues.push({
          actor,
          line,
          kind,
          scene,
          person,
          party: f.party,
          cast,
          board,
          background,
          custom: f.scene_art_key,
          portrait,
          ensemble: portrait ? ensemble : [],
          emotion: emotion(line),
          revision: f.revision,
          location: f.story_location,
          battleStart: first && cues.at(-1)?.revision !== f.revision,
        });
      }
    };
    const events = f.events || [];
    for (const e of events) {
      const scene = e.round || e.scene_round || f.scene;
      if (e.kind === "narration") {
        const start = cues.length;
        let quoted = false;
        e.text.split("\n").forEach((line, i) => {
          const npc = e.npc_lines?.find((n) => n.line === i);
          for (const sentence of sentences(line, false)) {
            const next = npc || quoted ? background : backdrop(sentence, background);
            if (next !== background) {
              background = next;
              ensemble = [];
            }
            for (const ch of sentence) {
              if ("“「".includes(ch)) quoted = true;
              if ("”」".includes(ch)) quoted = false;
            }
            const part = cues.length;
            const spoken = npc && !npc.narrator;
            add(spoken ? npc.name : "DM", sentence, spoken ? "npc" : "narration", scene, null, npc);
            for (let n = part; n < cues.length; n++) cues[n].sentenceStart = part;
          }
        });
        markHandoff(cues, start);
      } else if (
        e.kind === "action" ||
        e.kind === "stage_reply" ||
        e.kind === "story_power" ||
        e.operation === "check"
      ) {
        const person = f.party.find((c) => c.id === e.character_id);
        const dice =
          e.operation === "check" && e.result?.rolls?.flat().join(" / ");
        if (dice)
          add(
            e.actor,
            "D20 〔" + dice + "〕 · " +
              (e.result.natural === 1 && e.result.success === false ? "大失败 · " :
               e.result.natural === 20 && e.result.success === true ? "大成功 · " : "") + e.text,
            "dice",
            scene,
            person,
          );
        else {
          // Quoted words embedded in a longer sentence are not dialogue turns.
          const prefix = e.actor + " 尝试使用";
          const colon = e.text.indexOf("：");
          const declaration =
            e.kind === "story_power" &&
            e.text.startsWith(prefix) &&
            colon > prefix.length &&
            e.text.slice(colon + 1).trim();
          const start = cues.length;
          const text = declaration || e.text;
          for (const line of text.split(
            /(“[^”]*[。！？!?…]”|「[^」]*[。！？!?…]」)/u,
          ))
            add(
              e.actor,
              line,
              e.kind === "stage_reply" || /^[“「]/.test(line) ? "speech" : e.kind,
              scene,
              person,
            );
          directActor(cues, start);
          if (Array.isArray(e.stage_emotions)) {
            cues.slice(start).forEach((c, i) => {
              const face = e.stage_emotions[i];
              if (Number.isInteger(face) && face >= -1 && face <= 8)
                Object.assign(c, {emotion:face, close:false});
            });
          }
          if (declaration)
            for (let i = start; i < cues.length; i++)
              cues[i].spell = e.text.slice(prefix.length, colon);
        }
      }
    }
    if (withChat)
      for (const m of f.chat || [])
        add(
          m.name || m.companion_id,
          m.text,
          "chat",
          f.scene,
          f.party.find((c) => c.companion_id === m.companion_id),
        );
    if (f.battle) {
      const scene = events.find((e) => e.round)?.round || f.scene;
      const rows = combatLines(board);
      if (!rows.length && board.active && cues.at(-1)?.revision !== f.revision)
        rows.push("第 " + board.state.round + " 轮");
      for (const line of rows) add("战斗", line, "combat", scene);
      if (!board.active) {
        const end = events.find((e) => e.kind === "battle_end");
        add(
          "战果",
          end?.text || board.result?.outcome || "战斗结束",
          "result",
          scene,
        );
        board = null;
      }
    }
  }
  return cues;
}

function retime(cues, cps, speed) {
  let end = 0;
  for (const cue of cues) {
    cue.start = end;
    end += Math.round(
      Math.max(1800, 450 + (Array.from(cue.line).length * 1000) / cps) / speed,
    );
    cue.end = end;
  }
  return end;
}

function stamp(ms) {
  return (
    [
      Math.floor(ms / 3600000),
      Math.floor(ms / 60000) % 60,
      Math.floor(ms / 1000) % 60,
    ]
      .map((x) => String(x).padStart(2, "0"))
      .join(":") +
    "," +
    String(ms % 1000).padStart(3, "0")
  );
}
function subtitles(cues) {
  return cues
    .map((c, i) =>
      [
        i + 1,
        stamp(c.start) + " --> " + stamp(c.end),
        c.actor + "：" + c.line,
        "",
      ].join("\n"),
    )
    .join("\n");
}
