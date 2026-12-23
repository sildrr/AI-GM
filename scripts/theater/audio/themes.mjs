// Original motifs. The clock restarts only when the director changes music.
const tau = 2 * Math.PI;
const rad = Array.from({length: 128}, (_, n) => tau * 440 * 2 ** ((n - 69) / 12));
const themes = {
  opening: [0.24, [50, 47, 43, 45], [66, 69, 74, 0, 73, 69, 66, 0, 62, 66, 69, 71, 0, 69, 66, 0, 67, 71, 74, 78, 76, 74, 71, 0, 69, 0, 64, 66, 69, 73, 76, 0]],
  tavern: [0.32, [48, 43, 45, 41], [64, 67, 72, 67, 64, 60, 62, 67, 71, 74, 71, 67, 69, 72, 76, 72, 0, 69, 65, 69, 72, 69, 67, 0]],
  mischief: [0.21, [45, 40, 41, 40], [69, 0, 72, 76, 0, 75, 76, 0, 0, 71, 68, 0, 64, 0, 68, 0, 65, 0, 69, 72, 0, 71, 72, 0, 76, 0, 0, 71, 0, 68, 0, 0]],
  stealth: [0.36, [38, 38, 34, 33], [62, 0, 0, 65, 0, 0, 69, 0, 0, 0, 72, 69, 0, 0, 65, 0, 62, 0, 0, 0, 58, 0, 65, 0, 64, 0, 0, 61, 0, 0, 0, 0]],
  tension: [0.29, [38, 39, 38, 33], [50, 0, 57, 0, 62, 57, 0, 57, 51, 0, 58, 0, 63, 58, 0, 58, 50, 0, 57, 0, 65, 57, 62, 0, 52, 0, 61, 0, 64, 0, 61, 0]],
  home: [0.68, [48, 40, 41, 43], [72, 0, 67, 64, 0, 67, 71, 0, 67, 64, 0, 0, 69, 0, 65, 72, 0, 69, 67, 0, 62, 67, 71, 0]]
};
function ring(n, age, decay, harmonic) {
  if (!n || age < 0) return 0;
  const phi = rad[n] * age;
  return Math.min(1, age * 90) * Math.exp(-age * decay) *
    (Math.sin(phi) + harmonic * Math.sin(2.003 * phi) + .08 * Math.sin(3 * phi));
}
export function theme(name, t) {
  if (name === "quiet" || t < 0) return 0;
  const [beat, bass, melody] = themes[name];
  const tick = Math.floor(t/beat), age = t - tick * beat;
  const bar = melody.length / bass.length;
  const root = bass[Math.floor(tick / bar) % bass.length];
  const offset = tick % bar;
  const slow = name === "home", short = name === "mischief";
  let sound = 0;
  for (let j=0; j<=Math.min(tick, slow ? 5 : 3); j++) {
    const note = melody[(tick-j)%melody.length];
    sound += .59 * ring(note, age+j*beat, slow ? 1.45 : short ? 13 : 5, slow ? .16 : .32);
  }
  const phase = age+beat*offset;
  if (slow || name === "stealth") {
    sound += .52 * Math.sin(Math.PI * phase / (beat*bar)) *
      (Math.sin(rad[root]*phase) + .58*Math.sin(rad[root+7]*phase));
  } else {
    const stride = bar===6 ? 3 : 4;
    sound += .87 * ring(root+(offset>=stride ? 7 : 0), age+beat*(offset%stride), 5, .24);
    if (name==="tension" || name==="opening")
      sound += .85 * Math.sin(tau*(68*age+3*(1-Math.exp(-30*age)))) * Math.exp(-18*age) * (offset%2 ? .15 : 1);
    if (name==="tavern" && offset%3)
      sound += .23 * (ring(root+12,age,10,.36)+ring(root+19,age,10,.36));
  }
  return sound;
}
