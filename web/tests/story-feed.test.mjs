import test from "node:test";
import assert from "node:assert/strict";
import { selectFeedTarget, scrollFeedToEvent } from "../src/story-feed.ts";

test("a private Keeper clue is a scroll target for the receiving investigator", () => {
  const events = [{ seq: 1, kind: "narration" }, { seq: 2, kind: "coc_clue" }];
  assert.equal(selectFeedTarget(events, 1).seq, 2);
  assert.equal(selectFeedTarget(events, null).seq, 2);
});

const events = [
  { seq: 1, kind: "system" },
  { seq: 2, kind: "action" },
  { seq: 3, kind: "action" },
  { seq: 4, kind: "narration" },
];
test("initial load locates DM narration instead of the bottom sentinel", () => {
  assert.equal(selectFeedTarget(events, null).seq, 4);
});
test("first opening remains the target even with later system events", () => {
  assert.equal(
    selectFeedTarget([...events, { seq: 5, kind: "control" }], 1).seq,
    4,
  );
});
test("reconnecting to multiple unread rounds starts at the first unseen narration", () => {
  assert.equal(
    selectFeedTarget(
      [...events, { seq: 5, kind: "action" }, { seq: 6, kind: "narration" }],
      1,
    ).seq,
    4,
  );
});
test("returning to a campaign starts at its latest narration", () => {
  assert.equal(
    selectFeedTarget(
      [...events, { seq: 5, kind: "action" }, { seq: 6, kind: "narration" }],
      null,
    ).seq,
    6,
  );
});
test("activity and control updates do not force a scroll", () => {
  assert.equal(
    selectFeedTarget([...events, { seq: 5, kind: "control" }], 4),
    null,
  );
});
test("scroll targets the TOP of a long narration inside the feed, not the page", () => {
  let scroll;
  const feed = {
    scrollTop: 600,
    querySelector(selector) {
      assert.equal(selector, "#event-4");
      return { getBoundingClientRect: () => ({ top: 480, bottom: 1480 }) };
    },
    getBoundingClientRect: () => ({ top: 200 }),
    scrollTo(value) {
      scroll = value;
    },
  };
  scrollFeedToEvent(feed, 4);
  assert.deepEqual(scroll, { top: 880, behavior: "auto" });
});
test("empty campaign stays at the background at the top of the feed", () => {
  assert.equal(selectFeedTarget([{ seq: 1, kind: "system" }], null), null);
  let top;
  scrollFeedToEvent(
    {
      scrollTo(value) {
        top = value.top;
      },
    },
    null,
  );
  assert.equal(top, 0);
});

test("rules resolutions remain visible in the main feed while combat advances", () => {
  assert.equal(
    selectFeedTarget(
      [
        { seq: 1, kind: "narration" },
        { seq: 2, kind: "rules" },
      ],
      1,
    ).seq,
    2,
  );
});
