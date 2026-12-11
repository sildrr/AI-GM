/** Correlation/idempotency IDs only. Authentication tokens are issued by the server. */
let fallbackCounter = 0;

export function requestId(): string {
  const source = globalThis.crypto;
  try {
    if (typeof source?.randomUUID === "function") return source.randomUUID();
  } catch {
    // Some browser contexts expose an API but deny its use.
  }

  try {
    // Unlike randomUUID, getRandomValues is available on ordinary LAN HTTP pages.
    if (typeof source?.getRandomValues === "function") {
      const bytes = new Uint8Array(16);
      source.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
      return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10).join("")}`;
    }
  } catch {
    // Keep request correlation usable even in older/restricted browsers.
  }

  fallbackCounter += 1;
  const random = () => Math.floor(Math.random() * 0x100000000).toString(36);
  return `${Date.now().toString(36)}-${fallbackCounter.toString(36)}-${random()}-${random()}`;
}
