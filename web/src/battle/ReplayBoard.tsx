import { createRoot, type Root } from "react-dom/client";
import { flushSync } from "react-dom";
import { BoardLayers, type ObjectView, type Unit } from "./BoardLayers";
import { raisedBoard, type RaisedMap, type Point } from "./raised-board";
import { sceneTheme } from "./materials";
import { buildFx } from "./fx";

const guestSprites = import.meta.glob<string>("./assets/theater/*.webp", {
  eager: true, query: "?url", import: "default",
});
type Actor = Pick<
  Unit,
  "id" | "name" | "hp" | "max_hp" | "side" | "miniature_form"
> &
  Partial<Unit> & { location: Point; retreated?: boolean; form?: unknown };
type Journal = {
  revision: number;
  actor?: string;
  events?: Parameters<typeof buildFx>[0];
  command?: {
    intent?: {
      path?: Point[];
      target_id?: string;
      target_ids?: string[];
      point?: Point;
    };
  };
  state: {
    id: string;
    round: number;
    order: string[];
    turn_index: number;
    terrain: RaisedMap;
    cells: { location: Point; brightness: "bright" | "dim" | "dark" }[];
    lighting?: ("bright" | "dim" | "dark")[][];
    creatures: Record<string, Actor>;
    objects: Record<
      string,
      Partial<ObjectView> & {
        location: Point;
        kind: string;
        map_obstacle_id?: string;
        supports_ground?: boolean;
      }
    >;
    zones: Record<string, { cells?: Point[] }>;
  };
};
type Cast = {
  id: string;
  companion_id: string;
  sheet: { class_id: string; species?: string };
}[];
function snapshot(b: Journal) {
  const s = b.state;
  const units: Unit[] = Object.values(s.creatures)
    .filter((u) => !u.retreated)
    .map((u) => ({
      initiative: 0,
      stable: false,
      dead: false,
      banished: false,
      prone: false,
      distance: 0,
      temp_hp: 0,
      altitude: 0,
      ...u,
      position: u.location,
      visible: true,
      controlled: false,
      allied: u.side === "party",
      miniature_form: u.miniature_form || (u.form ? "wolf" : undefined),
    }));
  const objects: ObjectView[] = Object.entries(s.objects || {}).map(
    ([id, o]) => ({
      id,
      name: o.name || id,
      position: o.location,
      cells: o.cells || [],
      condition: o.condition || "intact",
      carried_by: o.carried_by,
      map_obstacle: !!o.map_obstacle_id,
      display_kind: o.supports_ground ? "bridge" : o.kind,
      interactions: [],
    }),
  );
  const lighting: NonNullable<typeof s.lighting> = [];
  for (const cell of s.cells)
    (lighting[cell.location.y] ??= [])[cell.location.x] = cell.brightness;
  return {
    units,
    objects,
    lighting: s.lighting || lighting,
    map: s.terrain,
    zones: Object.values(s.zones || {}).map((z) => ({ cells: z.cells || [] })),
  };
}

function Scene({
  b,
  cast,
  angle,
  auto,
}: {
  b: Journal;
  cast: Cast;
  angle: number;
  auto: boolean;
}) {
  const state = snapshot(b),
    s = b.state,
    theme = sceneTheme(state.map);
  const board = raisedBoard(state.map, theme === "cave", angle);
  const party = cast.map((p) => ({
    ...p, dnd: p.sheet, mode: "ai" as const,
    theaterSprite: guestSprites[`./assets/theater/${p.companion_id}-${p.sheet.class_id}.webp`],
  }));
  const positions = new Map(state.units.map((u) => [u.id, u.position]));
  const events = b.events || [];
  const fx = { ...buildFx(events, positions), id: b.revision };
  const current = b.actor || s.order[s.turn_index];
  const intent = b.command?.intent;
  // Only move along confirmed steps, never a planned path interrupted by a reaction.
  const moves = events.filter(
    (e) => e.kind === "move" && e.actor === current && e.origin && e.location,
  );
  const path: Point[] = moves.length
    ? [moves[0].origin as Point, ...moves.map((e) => e.location as Point)]
    : [];
  const focus = new Set([
    current,
    intent?.target_id,
    ...(intent?.target_ids || []),
  ]);
  for (const e of events) if (typeof e.target === "string") focus.add(e.target);
  const anchors = state.units
    .filter((u) => !u.banished)
    .map((u) => board.at(u.position, u.altitude));
  const points = state.units
    .filter((u) => focus.has(u.id))
    .map((u) => board.at(u.position, u.altitude));
  for (const p of path) points.push(board.at(p));
  if (intent?.point) points.push(board.at(intent.point));
  for (const item of fx.items)
    if (item.kind === "area")
      for (const p of item.cells) points.push(board.at(p));
  // Only crop empty margins. Keep every target and the height of its miniature inside the shot.
  const minY = Math.min(-8, ...anchors.map((p) => p.y - 70));
  let view = [-10, minY, board.width + 20, board.height - minY + 10];
  const closeup = events.some(
    (e) =>
      e.critical ||
      e.kind === "save" ||
      (e.kind === "damage" && s.creatures[String(e.target)]?.hp === 0),
  );
  if (auto && points.length && b.actor) {
    const xs = points.map((p) => p.x),
      ys = points.map((p) => p.y);
    const left = Math.min(...xs) - 75,
      right = Math.max(...xs) + 75,
      top = Math.min(...ys) - 105,
      bottom = Math.max(...ys) + 60;
    const w = Math.max(right - left, board.width * (closeup ? 0.36 : 0.55)),
      h = Math.max(bottom - top, board.height * (closeup ? 0.36 : 0.55));
    view = [(left + right - w) / 2, (top + bottom - h) / 2, w, h];
  }
  return (
    <svg
      className="combat-board"
      width="100%"
      height="100%"
      viewBox={view.join(" ")}
      aria-label="战场回放"
    >
      <BoardLayers
        {...{ state, board, theme, party, fx }}
        showGrid={false}
        walls={board.drawWalls(anchors)}
        unitClass={(u) =>
          [
            "combat-unit",
            u.side === "party" ? "party" : "enemy",
            u.id === current ? "current" : "",
            u.hp === 0 ? "down" : "",
          ].join(" ")
        }
      >
        {path.length > 1 && (
          <polyline
            className="combat-route-line"
            points={path
              .map((p) => {
                const q = board.at(p);
                return q.x + "," + q.y;
              })
              .join(" ")}
          />
        )}
      </BoardLayers>
    </svg>
  );
}
let root: Root | undefined;
export function show(
  element: HTMLElement,
  b: Journal,
  cast: Cast,
  angle: number,
  auto: boolean,
) {
  root ??= createRoot(element);
  flushSync(() => root!.render(null));
  flushSync(() =>
    root!.render(
      <Scene
        key={b.state.id + ":" + b.revision}
        {...{ b, cast, angle, auto }}
      />,
    ),
  );
  const moves = (b.events || []).filter(
    (e) => e.kind === "move" && e.actor && e.origin && e.location,
  );
  if (!moves.length) return;
  const terrain = b.state.terrain;
  const board = raisedBoard(terrain, sceneTheme(terrain) === "cave", angle);
  for (const unit of element.querySelectorAll<SVGGElement>("[data-piece]")) {
    const steps = moves.filter((e) => e.actor === unit.dataset.piece);
    if (!steps.length) continue;
    const path = [
      board.at(steps[0].origin as Point, Number(steps[0].origin_altitude || 0)),
      ...steps.map((e) =>
        board.at(e.location as Point, Number(e.altitude || 0)),
      ),
    ];
    unit.animate(
      path.map((p) => ({ transform: `translate(${p.x}px,${p.y}px)` })),
      { duration: Math.min(1650, steps.length * 280), easing: "ease-in-out" },
    );
  }
}
