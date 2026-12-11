export type StoryEvent = { seq: number; kind: string; check_id?: string };

/** Surface a pending check before falling back to the beginning of the narration. */
export function selectFeedTarget(
  events: StoryEvent[],
  previousSeq: number | null,
  pendingCheckIds?: ReadonlySet<string>,
) {
  const relevant = events.filter(
    (event) => previousSeq === null || event.seq > previousSeq,
  );
  const pendingCheck = events.find(
    (event) => event.kind === "check_request" && event.check_id && pendingCheckIds?.has(event.check_id),
  );
  if (pendingCheck) {
    return previousSeq === null || pendingCheck.seq > previousSeq ? pendingCheck : null;
  }
  if (previousSeq === null) {
    return (
      [...relevant]
        .reverse()
        .find(
          (event) => event.kind === "narration" || event.kind === "rules" || event.kind === "coc_clue",
        ) ??
      [...relevant].reverse().find((event) => event.kind === "action") ??
      null
    );
  }
  return (
    relevant.find(
      (event) => event.kind === "narration" || event.kind === "rules" || event.kind === "coc_clue",
    ) ??
    relevant.find((event) => event.kind === "action") ??
    null
  );
}

/** Scroll only the feed; scrollIntoView also moves the surrounding page. */
export function scrollFeedToEvent(feed: HTMLElement, eventSeq: number | null) {
  const target =
    eventSeq === null
      ? null
      : feed.querySelector<HTMLElement>(`#event-${eventSeq}`);
  const top = target
    ? feed.scrollTop +
      target.getBoundingClientRect().top -
      feed.getBoundingClientRect().top
    : 0;
  feed.scrollTo({ top, behavior: "auto" });
}
