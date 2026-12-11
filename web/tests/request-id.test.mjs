import test, { afterEach } from "node:test";
import assert from "node:assert/strict";
import { requestId } from "../src/request-id.ts";

const original = Object.getOwnPropertyDescriptor(globalThis, "crypto");
function crypto(value) {
  Object.defineProperty(globalThis, "crypto", { value, configurable: true });
}
afterEach(() => {
  if (original) Object.defineProperty(globalThis, "crypto", original);
  else delete globalThis.crypto;
});

test("uses native UUID support with the correct crypto receiver", () => {
  const source = {
    randomUUID() {
      assert.equal(this, source);
      return "native-uuid";
    },
  };
  crypto(source);
  assert.equal(requestId(), "native-uuid");
});
test("LAN HTTP without randomUUID uses getRandomValues and produces UUID v4 bits", () => {
  const source = {
    getRandomValues(bytes) {
      assert.equal(this, source);
      for (let i = 0; i < bytes.length; i++) bytes[i] = i;
      return bytes;
    },
  };
  crypto(source);
  assert.equal(requestId(), "00010203-0405-4607-8809-0a0b0c0d0e0f");
});
test("native API rejection falls back to the available random source", () => {
  crypto({
    randomUUID() {
      throw Error("unavailable");
    },
    getRandomValues(bytes) {
      return bytes.fill(255);
    },
  });
  assert.equal(requestId(), "ffffffff-ffff-4fff-bfff-ffffffffffff");
});
test("missing crypto still produces backend-compatible distinct request IDs", () => {
  crypto(undefined);
  const ids = Array.from({ length: 1000 }, requestId);
  assert.equal(new Set(ids).size, ids.length);
  assert(ids.every((id) => id.length >= 8 && id.length <= 100));
});
test("rejected random APIs do not prevent actions from being submitted", () => {
  crypto({
    getRandomValues() {
      throw Error("unavailable");
    },
  });
  assert(requestId().length >= 8);
});
