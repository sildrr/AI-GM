const $ = (id) => document.getElementById(id);
const { frames, assets, live } = JSON.parse($("data").textContent);
let cues = [],
  duration = 0,
  pos = 0,
  index = -1,
  playing = false,
  last = 0;
if(frames[0]?.sample){
  document.title="树屋战斗 · 演出样例";
  $("stage").classList.add("sample");
}
const brands = {
  deepseek: "DeepSeek",
  claude: "Claude",
  gemini: "Gemini",
  gpt: "GPT",
};
$("art").style.backgroundImage = "url(" + assets.backdrop + ")";
function resize() {
  const w = innerWidth,
    h = innerHeight - document.querySelector("footer").offsetHeight;
  const scale = Math.min(w / 1920, h / 1080);
  Object.assign($("stage").style, {
    transform: "scale(" + scale + ")",
    left: (w - 1920 * scale) / 2 + "px",
    top: (h - 1080 * scale) / 2 + "px",
  });
}
new ResizeObserver(resize).observe(document.querySelector("footer"));
window.onresize = resize;

let angle = 0,
  shown = null,
  animations = [],
  shotStart = 0;
function drawMap(c) {
  const b = c.board,
    s = b.state;
  $("map").hidden = $("turn").hidden = false;
  $("turn").textContent =
    "第 " +
    c.scene +
    " 幕   ◇   第 " +
    s.round +
    " 轮    ·    " +
    (b.active
      ? s.creatures[b.actor || s.order[s.turn_index]]?.name || "先攻"
      : "战斗结束");
  if (shown !== b) {
    TheaterBoard.show($("map"), b, c.party, angle, $("auto").checked);
    animations = $("map").getAnimations({ subtree: true });
    for (const a of animations) a.pause();
    shown = b;
    let first = index;
    while (first > 0 && cues[first - 1].board === b) first--;
    shotStart = cues[first].start;
  }
}
function rerender() {
  shown = null;
  if (cues[index]?.board) {
    drawMap(cues[index]);
    seek(pos);
  }
}
$("rotate").onclick = () => {
  angle = (angle + 60) % 360;
  rerender();
};
$("auto").onchange = rerender;
$("chat").onchange = () => {
  const rev = cues[index]?.revision;
  refresh();
  jump(cues.findIndex((c) => c.revision >= rev));
};
function actors(c) {
  const key = [
    "custom-" + c.custom,
    "custom-" + c.scene,
    c.background,
    "backdrop",
  ].find((k) => assets[k]);
  if ($("art").dataset.scene !== key) {
    $("art").dataset.scene = key;
    $("art").style.backgroundImage = "url(" + assets[key] + ")";
  }
  const expression = !c.board && assets["faces-" + c.portrait] ? c.emotion : -1;
  const group =
    c.board || c.kind === "chat" ? [] : c.ensemble.filter((k) => assets[k]);
  const stamp = JSON.stringify([group, c.portrait, expression, c.close]);
  if ($("ensemble").dataset.group !== stamp) {
    $("ensemble").dataset.group = stamp;
    $("ensemble").replaceChildren();
    group.forEach((k, i) => {
      const speaking = k === c.portrait;
      const img = new Image();
      let actor = img;
      if (speaking && expression >= 0) {
        actor = document.createElement("div");
        actor.append(img);
        actor.classList.add("expression");
        if (c.close) actor.classList.add("close");
        img.src = assets["faces-" + k];
        img.style.left = -(expression % 3) * 100 + "%";
        img.style.top = -Math.floor(expression / 3) * 100 + "%";
      } else {
        img.src = assets[k];
      }
      actor.classList.add(speaking ? "speaker" : "listener");
      if (assets["faces-" + k]) actor.classList.add("player-art");
      if (assets["cel-" + k]) actor.classList.add("cel");
      actor.dataset.portrait = k;
      actor.style.left =
        (group.length === 1
          ? 980
          : group.length === 2
            ? [1130, 600][i]
            : [940, 440, 1420][i]) + "px";
      $("ensemble").append(actor);
    });
  }
}
function draw(c) {
  $("stage").classList.toggle("combat", !!c.board);
  $("module-title").hidden = c !== cues[0];
  $("scene").textContent =
    "第 " +
    c.scene +
    " 幕" +
    (typeof c.location === "string" ? "  /  " + c.location : "");
  $("who").textContent = c.actor;
  $("line").textContent = c.line;
  const id = c.person?.companion_id;
  $("model").textContent =
    c.cast[id] || (c.actor === "DM" ? c.cast.dm : "") || "";
  actors(c);
  const tag = {
    dice: "检定",
    chat: "桌外",
    action: "行动",
    speech: "对白",
    story_power: "施法",
    npc: "对白",
  }[c.kind];
  if (tag) $("model").textContent += "  ·  " + (c.spell || tag);
  $("party").replaceChildren();
  for (const p of c.party) {
    const row = document.createElement("article"),
      key = p.companion_id;
    row.classList.toggle(
      "active",
      p.id === c.person?.id || p.id === c.board?.actor,
    );
    const img = new Image(),
      name = document.createElement("div"),
      info = document.createElement("span");
    const bar = document.createElement("i"),
      fill = document.createElement("em");
    if (assets[key]) img.src = assets[key];
    name.textContent = p.name;
    const unit = c.board?.state.creatures[p.id] || p;
    info.textContent =
      (brands[key] || key) + " · " + unit.hp + "/" + unit.max_hp;
    fill.style.width =
      Math.max(0, Math.min(100, (100 * unit.hp) / unit.max_hp)) + "%";
    bar.append(fill);
    row.append(img, name, info, bar);
    $("party").append(row);
  }
  $("map").hidden = !c.board;
  if (c.board) drawMap(c);
  else {
    shown = null;
    animations = [];
    $("turn").hidden = true;
  }
  $("chapters").value = String(c.scene);
  $("battles").value = "";
}
function seek(ms) {
  pos = Math.max(0, Math.min(duration, ms));
  $("seek").value = pos;
  $("clock").textContent = stamp(pos).slice(0, 8);
  if (!cues.length) return;
  let lo = 0,
    hi = cues.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (cues[mid].end <= pos) lo = mid + 1;
    else hi = mid;
  }
  if (lo !== index) {
    index = lo;
    draw(cues[index]);
  }
  for (const a of animations)
    a.currentTime = Math.max(0, pos - shotStart) * parseFloat($("speed").value);
}
function timing() {
  const current = cues[index];
  const fraction = current
    ? (pos - current.start) / (current.end - current.start)
    : 0;
  shown = null;
  index = -1;
  duration = retime(cues, +$("cps").value, parseFloat($("speed").value));
  $("length").textContent = stamp(duration).slice(0, 8);
  $("seek").max = duration;
  seek(
    current ? current.start + fraction * (current.end - current.start) : pos,
  );
}
function refresh() {
  cues = timeline(frames, $("chat").checked);
  index = -1;
  $("chapters").replaceChildren(
    ...Array.from(
      new Set(cues.map((c) => c.scene)),
      (n) => new Option("第 " + n + " 幕", n),
    ),
  );
  $("battles").replaceChildren(new Option("跳转战斗", ""));
  cues.forEach((c, i) => {
    if (c.battleStart)
      $("battles").add(
        new Option(
          "战斗 " + $("battles").length + " · 第 " + c.scene + " 幕",
          i,
        ),
      );
  });
  $("battles").disabled = $("battles").length === 1;
  $("status").textContent =
    (live ? "跟随录像" : "离线") + " · " + cues.length + " 句";
  timing();
}
function pause() {
  playing = false;
  $("play").textContent = pos >= duration ? "重播" : "播放";
}
function toggle() {
  if (playing) return pause();
  if (pos >= duration && duration) seek(0);
  playing = true;
  last = performance.now();
  $("play").textContent = "暂停";
}
function tick(now) {
  if (playing) {
    seek(pos + Math.max(0, now - last));
    last = now;
    if (pos >= duration && !live) pause();
  }
  requestAnimationFrame(tick);
}
function jump(i) {
  if (!cues[i]) return;
  seek(cues[i].start);
  pause();
}
$("play").onclick = toggle;
$("seek").oninput = () => {
  seek(+$("seek").value);
  pause();
};
$("back").onclick = () => jump(index - 1);
$("next").onclick = () => jump(index + 1);
$("chapters").onchange = () =>
  jump(cues.findIndex((c) => String(c.scene) === $("chapters").value));
$("battles").onchange = () => {
  if ($("battles").value !== "") jump(+$("battles").value);
};
function chapter(delta) {
  const select = $("chapters"),
    i = select.selectedIndex + delta;
  if (select.options[i]) {
    select.selectedIndex = i;
    select.onchange();
  }
}
$("prevScene").onclick = () => chapter(-1);
$("nextScene").onclick = () => chapter(1);
$("speed").onchange = timing;
$("cps").onchange = () => {
  $("cps").value = Math.min(20, Math.max(2, +$("cps").value || 7));
  timing();
};
$("srt").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob(["\ufeff", subtitles(cues)], { type: "text/plain;charset=utf-8" }),
  );
  a.download = "theater.srt";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
$("full").onclick = async () => {
  if (document.fullscreenElement) return document.exitFullscreen();
  document.querySelector("footer").hidden = true;
  resize();
  try {
    await document.documentElement.requestFullscreen();
  } catch {
    restore();
  }
};
function restore() {
  document.querySelector("footer").hidden = false;
  resize();
}
document.onfullscreenchange = () => {
  if (!document.fullscreenElement) restore();
  resize();
};
document.onkeydown = (e) => {
  if (
    e.target.matches("input[type=number],select") &&
    !document.fullscreenElement
  )
    return;
  const fn = {
    " ": toggle,
    ArrowLeft: $("back").onclick,
    ArrowRight: $("next").onclick,
    ArrowUp: $("prevScene").onclick,
    ArrowDown: $("nextScene").onclick,
    f: $("full").onclick,
  }[e.key];
  if (typeof fn === "function" && !Object.hasOwn(Object.prototype, e.key)) {
    e.preventDefault();
    fn();
  }
};
refresh();
resize();
requestAnimationFrame(tick);
async function follow() {
  try {
    const res = await fetch("/since/" + (frames.at(-1)?.revision ?? 0));
    if (!res.ok) throw Error();
    const data = await res.json();
    if (data.length) {
      frames.push(...data);
      refresh();
    }
    $("status").textContent = "跟随录像 · " + cues.length + " 句";
  } catch {
    $("status").textContent = "观战连接中断 · 自动重连";
  }
  setTimeout(follow, 4000);
}
if (live) {
  $("latest").hidden = false;
  $("latest").onclick = () => {
    const revision = cues.at(-1)?.revision;
    jump(cues.findIndex((c) => c.revision === revision));
    if (!playing) toggle();
  };
  follow();
}
