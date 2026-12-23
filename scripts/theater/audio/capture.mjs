// The browser is an isolated, local renderer. No listening debugging port.
import fs from "node:fs";
import { spawn } from "node:child_process";
import { pathToFileURL } from "node:url";
import path from "node:path";
const { rows, fps, chat } = JSON.parse(fs.readFileSync("score.json", "utf8"));
const chrome = spawn(
  process.argv[2],
  [
    "--headless",
    // Agent sandboxes (Seatbelt) block Chrome's own sandbox + GPU subprocess
    // init; this renderer only touches local files with DNS disabled.
    "--no-sandbox",
    "--disable-background-networking",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-sync",
    "--disable-extensions",
    "--host-resolver-rules=MAP * ~NOTFOUND",
    "--remote-debugging-pipe",
    "--user-data-dir=" + path.resolve("profile"),
  ],
  { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] },
);
let count = 0,
  sessionId,
  buf = "";
const pending = new Map();
chrome.stdio[4].setEncoding("utf8");
chrome.stdio[4].on("data", (chunk) => {
  buf += chunk;
  let sep;
  while ((sep = buf.indexOf("\0")) !== -1) {
    const msg = JSON.parse(buf.slice(0, sep));
    buf = buf.slice(sep + 1);
    const cb = pending.get(msg.id);
    if (cb) {
      pending.delete(msg.id);
      cb(msg);
    }
  }
});
chrome.on("exit", () => {
  for (const cb of pending.values()) cb({ error: "Chrome exited" });
});
function call(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++count;
    const timer = setTimeout(() => reject(Error("Timeout: " + method)), 45000);
    pending.set(id, (msg) => {
      clearTimeout(timer);
      msg.error
        ? reject(Error(JSON.stringify(msg.error)))
        : resolve(msg.result);
    });
    chrome.stdio[3].write(
      JSON.stringify({ id, sessionId, method, params }) + "\0",
    );
  });
}
async function evaluate(expression) {
  const res = await call("Runtime.evaluate", {
    expression,
    returnByValue: true,
    awaitPromise: true,
  });
  if (res.exceptionDetails)
    throw Error(
      res.exceptionDetails.exception?.description || res.exceptionDetails.text,
    );
  return res.result.value;
}
try {
  const { targetId } = await call("Target.createTarget", {
    url: "about:blank",
  });
  sessionId = (await call("Target.attachToTarget", { targetId, flatten: true }))
    .sessionId;
  await call("Emulation.setDeviceMetricsOverride", {
    width: 1920,
    height: 1080,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await call("Page.navigate", {
    url: pathToFileURL(path.resolve("stage.html")).href,
  });
  for (let i = 0; i < 150; i++) {
    if (
      await evaluate(
        'typeof seek==="function" && document.readyState==="complete"',
      )
    )
      break;
    await new Promise((r) => setTimeout(r, 100));
  }
  await evaluate(`(async()=>{
   document.querySelector('footer').hidden=true;
   $('chat').checked=${chat};refresh();resize();pause();
   await document.fonts.ready;
   const visible=cues.filter(c=>c.scene>=${rows[0].scene} && c.scene<=${rows.at(-1).scene});
   const keys=new Set(visible.map(c=>c.background));
   window.preload=Object.entries(assets).filter(([k])=>keys.has(k)||k.startsWith('custom-')||k.startsWith('faces-')).map(([,v])=>{const img=new Image();img.src=v;return img});
   await Promise.all(window.preload.map(img=>img.decode()));
   return true;
 })()`);
  let list = "ffconcat version 1.0\n",
    last,
    shot = 0;
  for (const [j, r] of rows.entries()) {
    const frames = r.end - r.start;
    // Snapshot static dialogue once. Render the active animation interval at full rate.
    const moving = r.battle && rows[j - 1]?.revision !== r.revision;
    const n = moving ? Math.min(frames, Math.ceil(fps * (r.animationSeconds ?? 7))) : 1;
    const actual = await evaluate(`(async()=>{
     jump(${r.index});
     await Promise.all([...document.images].filter(i=>i.src).map(i=>i.decode()));
     await document.fonts.ready;
     return {line:$('line').textContent,actor:$('who').textContent,anim:animations.length};
   })()`);
    if (actual.line !== r.line || actual.actor !== r.actor)
      throw Error("Cue mismatch at " + j);
    const limit = actual.anim ? n : 1;
    for (let k = 0; k < limit; k++) {
      if (moving)
        await evaluate(
          `for(const a of animations)a.currentTime=${(k * 1000) / fps}`,
        );
      const img = await call("Page.captureScreenshot", {
        format: "jpeg",
        quality: 96,
        fromSurface: true,
      });
      last = "frame" + shot++ + ".jpg";
      fs.writeFileSync(last, Buffer.from(img.data, "base64"));
      const duration = k === limit - 1 ? frames - k : 1;
      list +=
        "file " +
        last +
        "\noption framerate " +
        fps +
        "\nduration " +
        (duration / fps).toFixed(9) +
        "\n";
    }
    if ((j + 1) % 20 === 0) console.log("Captured", j + 1, "/", rows.length);
  }
  fs.writeFileSync(
    "shots.ffconcat",
    list + "file " + last + "\noption framerate " + fps + "\n",
  );
} finally {
  chrome.kill("SIGTERM");
}
