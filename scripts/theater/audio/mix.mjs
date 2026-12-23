// Original chamber score and Foley. Stream per cue so memory is independent of show length.
import { theme } from "./themes.mjs";
import fs from "node:fs";
import path from "node:path";
const {
  rows,
  levels,
  cache,
  step,
  rate: R,
} = JSON.parse(fs.readFileSync("score.json", "utf8"));
const out = fs.openSync("mix.pcm", "w");
const tau = Math.PI * 2;
let seed = 93473;
function noise() {
  seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
  return seed / 2147483648 - 1;
}
const hz = (n) => 440 * 2 ** ((n - 69) / 12);
const chords = [
  [50, 57, 65, 69],
  [46, 53, 62, 65],
  [48, 55, 64, 67],
  [45, 52, 61, 64],
  [50, 57, 65, 72],
  [43, 50, 58, 65],
  [46, 53, 62, 69],
  [45, 52, 61, 67],
];
const pattern = [
  0, 2, 1, 3, 2, 1, 0, 2, 3, 1, 2, 1, 0, 1, 3, 2, 1, 2, 0, 2, 1, 2, 3, 1,
];
const beat = 0.39;
function music(t, battle) {
  const pulse = t / (battle ? 0.255 : beat),
    k = Math.floor(pulse);
  let value = 0;
  for (let i = 0; i < 5 && i <= k; i++) {
    const step = k - i,
      bar = Math.floor(step / 6),
      notes = chords[bar % 8];
    const age = (pulse - step) * (battle ? 0.255 : beat),
      offset = step % 6;
    const note =
      notes[pattern[step % pattern.length]] +
      (bar % 8 === 5 && offset === 3 ? 12 : 0);
    const phi = tau * age * hz(note);
    const env =
      Math.min(1, age * 85) * Math.exp(-age * (offset === 0 ? 2.4 : 4.1));
    value +=
      env *
      (Math.sin(phi) + 0.3 * Math.sin(2.001 * phi) + 0.12 * Math.sin(3 * phi)) *
      (offset === 0 ? 1.1 : 0.63);
    if (offset === 0) value += Math.sin(phi / 2) * env * 0.5;
    if (battle && offset % 3 === 0)
      value +=
        Math.sin(tau * (71 * age + 4 * (1 - Math.exp(-20 * age)))) *
        Math.exp(-12 * age) *
        1.8;
  }
  return value;
}
function effects(row, prev) {
  const sounds = [];
  function add(type, at, amp, frequency, len, pan = 0) {
    sounds.push({ type, at, amp, frequency, len, pan });
  }
  const txt = row.line,
    events = row.events;
  if (row.kind === "dice" || events.includes("roll"))
    for (let i = 0; i < 7; i++)
      add(
        "wood",
        0.02 + i * 0.048 + 0.015 * noise(),
        0.14 - i * 0.012,
        610 + noise() * 185,
        0.09,
        -0.6 + i * 0.2,
      );
  if (
    (row.kind === "story_power" && prev?.revision !== row.revision) ||
    events.includes("area") ||
    events.includes("heal")
  )
    [74, 81, 86, 89].forEach((n, i) =>
      add("chime", 0.02 + i * 0.105, 0.048, hz(n), 1.45, -0.45 + i * 0.3),
    );
  if (events.includes("damage") || events.includes("final_hit")) {
    add("rustle", 0.06, 0.12, 0, 0.21, -0.25);
    add("wood", 0.27, 0.2, 113, 0.45);
    add("chime", 0.27, 0.055, 1220, 0.75, 0.25);
  }
  if (/蹄声|脚步声|跑到|跑开|快步/.test(txt) || events.includes("move"))
    for (let i = 0; i < 6; i++)
      add(
        "wood",
        0.06 + i * 0.145 + (i % 2) * 0.04,
        0.09,
        137 + noise() * 35,
        0.15,
        0.5 - i * 0.18,
      );
  if (/羊皮纸|卷轴.*展开/.test(txt)) add("rustle", 0.14, 0.046, 0, 0.62, 0.25);
  if (/开门|推门|关门/.test(txt)) add("wood", 0.16, 0.125, 95, 0.25, -0.45);
  if (row.scene !== prev?.scene) add("chime", 0.03, 0.042, 587, 1.1, 0.18);
  return sounds;
}
function tone(s, t) {
  const u = t - s.at;
  if (u < 0 || u >= s.len) return 0;
  const x = tau * u * s.frequency;
  if (s.type === "wood")
    return (
      s.amp *
      Math.exp((-6 * u) / s.len) *
      (0.7 * Math.sin(x) + 0.33 * Math.sin(2.72 * x) + 0.55 * noise())
    );
  if (s.type === "rustle")
    return (
      s.amp *
      Math.sin((Math.PI * u) / s.len) *
      noise() *
      (0.6 + 0.35 * Math.sin(49 * u))
    );
  return (
    s.amp *
    Math.min(1, 200 * u) *
    Math.exp((-4.5 * u) / s.len) *
    (Math.sin(x) + 0.18 * Math.sin(x * 2.71))
  );
}
let air = 0,
  wind = 0,
  duck = 1,
  peak = 0;
const length = rows.at(-1).end * step;
let cueStart = 0, cueEnd = 0;
for (const [j, row] of rows.entries()) {
  if (row.music && row.music !== rows[j-1]?.music) {
    cueStart = row.start * step;
    let next = j+1;
    while (rows[next]?.music === row.music) next++;
    cueEnd = (rows[next]?.start ?? rows.at(-1).end)*step;
  }
  const file = fs.readFileSync(path.join(cache, row.file));
  const data = file.indexOf("data", 36) + 8;
  if (data < 44 || file.length < data + row.samples * 2)
    throw Error("Invalid PCM: " + row.file);
  const count = (row.end - row.start) * step;
  const buffer = Buffer.alloc(count * 4),
    sounds = effects(row, rows[j - 1]);
  const outside = !["inn", "upstairs", "bedroom"].includes(row.background);
  for (let i = 0; i < count; i++) {
    const absolute = row.start * step + i,
      t = absolute / R;
    const vi = i - row.lead,
      speaking = vi >= 0 && vi < row.samples;
    const voice = speaking
      ? (file.readInt16LE(data + vi * 2) / 32768) * row.gain * levels.speech
      : 0;
    duck += ((speaking ? 0.54 : 1) - duck) * (speaking ? 0.002 : 0.00018);
    const score = row.music
      ? theme(row.music, (absolute-cueStart)/R) * .064 * levels.music *
        Math.min(1,(absolute-cueStart)/(.24*R),(cueEnd-absolute)/(.48*R))
      : music(t, row.battle) * 0.055 * levels.music;
    air += 0.13 * (noise() - air);
    wind += 0.009 * (air - wind);
    let env = wind * (outside ? 0.18 : 0.07) + air * 0.008;
    if (outside && t % 9 < 0.44) {
      const u = t % 9;
      env +=
        0.012 *
        Math.sin(u * tau * (1520 + 180 * Math.sin(12 * u))) *
        Math.sin((Math.PI * u) / 0.44);
    }
    let left = voice + (score * 0.94 + env * levels.ambience) * duck;
    let right = voice + (score * 1.06 + env * levels.ambience * 0.8) * duck;
    for (const s of sounds) {
      const z = tone(s, i / R) * levels.effects;
      left += z * (1 - s.pan);
      right += z * (1 + s.pan);
    }
    const fade = Math.min(
      1,
      absolute / (R * 0.17),
      (length - absolute) / (R * 0.72),
    );
    for (let ch = 0; ch < 2; ch++) {
      let v = fade * (ch === 0 ? left : right);
      if (Math.abs(v) > 0.8)
        v =
          Math.sign(v) * (0.8 + 0.155 * Math.tanh((Math.abs(v) - 0.8) / 0.155));
      peak = Math.max(peak, Math.abs(v));
      buffer.writeInt16LE(Math.round(v * 32767), i * 4 + ch * 2);
    }
  }
  fs.writeSync(out, buffer);
}
fs.closeSync(out);
console.log("Stereo mix peak", (20 * Math.log10(peak)).toFixed(1), "dBFS");
