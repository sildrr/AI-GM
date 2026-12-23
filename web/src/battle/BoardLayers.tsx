import { useId, type ReactNode } from "react";
import { raisedBoard, points, type RaisedMap } from "./raised-board";
import { MaterialPatterns, surfaces, sceneTheme } from "./materials";
import campfireSprite from "./assets/campfire.webp";
import { miniature, type PartyMember } from "./miniatures";
import type { FxBatch } from "./fx";
import "./combat-panel.css";
type Point = { x: number; y: number };
type LightLevel = "bright" | "dim" | "dark";
export const LIGHT_LABEL: Record<LightLevel, string> = {
  bright: "明亮",
  dim: "微光",
  dark: "黑暗",
};
export type Unit = {
  id: string;
  name: string;
  hp: number;
  max_hp: number;
  temp_hp: number;
  side: string;
  position: Point;
  altitude: number;
  visible: boolean;
  allied: boolean;
  controlled: boolean;
  initiative: number;
  stable: boolean;
  dead: boolean;
  banished: boolean;
  prone: boolean;
  distance: number;
  miniature_form?: string;
  companion_id?: string;
  human?: boolean;
};
export type ObjectView = {
  id: string;
  name: string;
  position: Point;
  cells: Point[];
  condition: string;
  carried_by?: string;
  map_obstacle: boolean;
  display_kind?: string;
  interactions: string[];
  interaction_labels?: Record<string, string>;
};
const pointKey = (point?: Point) => (point ? `${point.x},${point.y}` : "");
/** Two-character token labels; when names share a prefix, use their distinguishing ends. */
function tokenLabels(units: Unit[]) {
  const count = new Map<string, number>();
  for (const u of units)
    count.set(u.name.slice(0, 2), (count.get(u.name.slice(0, 2)) ?? 0) + 1);
  return new Map(
    units.map((u) => [
      u.id,
      (count.get(u.name.slice(0, 2)) ?? 0) > 1 && u.name.length > 2
        ? u.name.slice(-2)
        : u.name.slice(0, 2),
    ]),
  );
}

type Board = ReturnType<typeof raisedBoard>;
type Props = {
  board: Board;
  party: PartyMember[];
  showGrid: boolean;
  walls: Board["walls"];
  state: {
    map: RaisedMap & {
      light_sources?: { position: Point; bright_ft: number; dim_ft: number }[];
    };
    lighting?: LightLevel[][];
    units: Unit[];
    objects: ObjectView[];
    zones: { cells: Point[] }[];
  };
  theme?: ReturnType<typeof sceneTheme>;
  fx?: FxBatch & { id: number };
  unitClass: (unit: Unit) => string;
  selectUnit?: (unit: Unit) => void;
  objectId?: string;
  targets?: string[];
  pickObject?: (obj: ObjectView) => void;
  moving?: boolean;
  pickPoint?: (p: Point) => void;
  setHover?: (p: Point) => void;
  tileInfo?: (
    p: Point,
    key: string,
    region: RaisedMap["regions"][number],
  ) => { enabled: boolean; classes: string; preview: boolean };
  children?: ReactNode;
};
/** Presentation only. Both live play and recorded snapshots supply resolved state. */
export function BoardLayers({
  board,
  state,
  party,
  theme,
  showGrid,
  walls,
  unitClass,
  fx,
  selectUnit,
  objectId,
  targets = [],
  pickObject,
  moving,
  pickPoint,
  setHover,
  tileInfo,
  children,
}: Props) {
  const pieces = new Map(
    state?.units.map((unit) => [unit.id, miniature(unit, party)]),
  );
  const paintId = useId().replace(/:/g, "");
  const labels = tokenLabels(state.units);
  const zoneCells = new Set(
    state.zones.flatMap((zone) => zone.cells.map(pointKey)),
  );
  const groundGaps = new Set(state.map.blocked_ground?.map(pointKey));
  const paint = surfaces(state.map, theme, paintId);
  // Skip per-cell blend compositing on large boards, but retain the terrain texture.
  const detailedFloor = state.map.width * state.map.height <= 400;
  const tokenFx = fx?.tokens ?? {};

  return (
    <>
      <defs>
        <MaterialPatterns
          paint={paint}
          prefix={paintId}
          project={board.floorTransform}
        />
        <linearGradient id={`${paintId}-depth`} x2="0%" y2="100%">
          <stop stopColor="#221a16" stopOpacity=".08" />
          <stop offset=".72" stopColor="#161017" stopOpacity=".37" />
          <stop offset="1" stopColor="#08080d" stopOpacity=".85" />
        </linearGradient>
        <linearGradient id="token-metal" x1="0%" x2="10%" y1="0%" y2="100%">
          <stop offset="0%" stopColor="#fff4d6" stopOpacity=".31" />
          <stop offset="100%" stopColor="#090c18" stopOpacity=".35" />
        </linearGradient>
        <radialGradient id={`${paintId}-glow`}>
          <stop offset="0" stopColor="currentColor" stopOpacity=".9" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </radialGradient>
      </defs>
      {board.tiles.flatMap((tile) =>
        tile.rim
          .filter((edge) => !edge.front)
          .map((edge) => (
            <g
              key={`rim:${pointKey(tile.position)}:${edge.index}`}
              className="cave-rim"
              pointerEvents="none"
            >
              <polygon points={edge.face} fill={paint.riser} />
              <polygon points={edge.cap} fill={paint.top(tile.region)} />
            </g>
          )),
      )}
      {board.tiles.map((tile) => {
        const { position: p, region, index } = tile,
          key = pointKey(p);
        const light = state.lighting?.[p.y]?.[p.x];

        const { enabled, classes, preview } = tileInfo?.(p, key, region) ?? {
          enabled: false,
          classes: "",
          preview: false,
        };
        const top = tile.top;
        return (
          <g key={key}>
            {tile.faces.map((face) => (
              <g
                key={face.index}
                className="combat-riser"
                aria-hidden="true"
                pointerEvents="none"
              >
                <polygon points={face.polygon} fill={paint.edge(region)} />
                <polygon
                  points={face.polygon}
                  fill={`url(#${paintId}-depth)`}
                />
                <polygon
                  points={face.polygon}
                  className={`cliff-light ${face.lower ? (state.lighting?.[face.lower.y]?.[face.lower.x] ?? "") : ""}`}
                />
                <polyline points={face.lip} className="rock-lip" />
              </g>
            ))}
            {!groundGaps.has(key) && (
              <polygon
                points={top}
                fill={paint.top(region)}
                className="board-stone"
                aria-hidden="true"
                pointerEvents="none"
              />
            )}
            {detailedFloor && !groundGaps.has(key) && (
              <polygon
                points={top}
                className={`terrain-light ${light ?? ""}`}
                aria-hidden="true"
                pointerEvents="none"
              />
            )}
            <polygon
              points={top}
              className={`combat-tile ${detailedFloor ? "" : "matte"} region-${index % 5} ${light ? "light-" + light : ""} ${region.elevation_ft ? "raised" : ""} ${groundGaps.has(key) ? "gap" : ""} ${zoneCells.has(key) ? "zone" : ""} ${classes}`}
              role={enabled ? "button" : undefined}
              tabIndex={enabled ? 0 : undefined}
              aria-label={`坐标 ${p.x}, ${p.y} · ${region.name} · 高度 ${region.elevation_ft} 尺${light ? " · " + LIGHT_LABEL[light] : ""}${preview ? " · 法术范围" : ""}`}
              onClick={() => pickPoint?.(p)}
              onMouseEnter={() => enabled && setHover?.(p)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  pickPoint?.(p);
                }
              }}
            >
              <title>
                {region.name} · {p.x},{p.y} · {region.elevation_ft} 尺
                {light ? " · " + LIGHT_LABEL[light] : ""}
              </title>
            </polygon>
          </g>
        );
      })}
      {board.stairways.map((stairway) => (
        <g key={stairway.id} className="raised-stair" pointerEvents="none">
          {stairway.steps.map((step) => (
            <g key={step.top}>
              <polygon points={step.riser} className="stair-riser" />
              <polygon
                points={step.top}
                className="stair-top"
                style={{ fill: paint.top(stairway.region) }}
              />
            </g>
          ))}
          <title>
            楼梯 · {stairway.zStart} 尺至 {stairway.zEnd} 尺
          </title>
        </g>
      ))}
      {board.tiles.flatMap((tile) =>
        tile.rim
          .filter((edge) => edge.front)
          .map((edge) => (
            <g
              key={`rim:${pointKey(tile.position)}:${edge.index}`}
              className="cave-rim front"
              pointerEvents="none"
            >
              <polygon points={edge.face} fill={paint.riser} />
              <polygon points={edge.cap} fill={paint.top(tile.region)} />
            </g>
          )),
      )}
      {state.map.light_sources?.map((source, i) => {
        const p = board.at(source.position);
        const campfire =
          source.bright_ft > 0 &&
          (state.objects.some(
            (obj) =>
              !obj.carried_by &&
              pointKey(obj.position) === pointKey(source.position) &&
              /篝火|营火|campfire/i.test(obj.name),
          ) ||
            state.map.regions.some(
              (r) =>
                /篝火|营火|campfire/i.test(r.name) &&
                r.runs.some(
                  ([y, x, n]) =>
                    source.position.y === y &&
                    source.position.x >= x &&
                    source.position.x < x + n,
                ),
            ));
        return (
          <g
            key={i}
            className={`raised-light ${source.bright_ft ? "bright" : "dim"}`}
            transform={`translate(${p.x},${p.y})`}
            pointerEvents="none"
          >
            <ellipse
              rx={campfire ? 38 : 17}
              ry={campfire ? 23 : 11}
              fill={`url(#${paintId}-glow)`}
            />
            {campfire && (
              <image
                href={campfireSprite}
                width={43}
                height={48}
                x={-21.5}
                y={-39}
                preserveAspectRatio="xMidYMax meet"
              />
            )}
            <title>{campfire ? "篝火" : "环境光源"}</title>
          </g>
        );
      })}
      {showGrid &&
        board.labels.map((label) => (
          <g
            key={label.id}
            className="terrain-callout"
            pointerEvents="none"
            transform={`translate(${label.position.x},${label.position.y})`}
          >
            <path d="M0 0L-10 -17H-21" />
            <circle r={2.5} />
            <text x={-21} y={-24} className="raised-terrain-label">
              {label.text}
            </text>
          </g>
        ))}
      {children}
      {[
        ...walls.map(({ wall, depth, bottom, crest, face, cap, end, cut }) => ({
          depth,
          node: (
            <g
              key={wall.id}
              className={`raised-obstacle ${wall.kind} ${cap ? "stone-wall" : ""} ${cut ? "cutaway" : ""} ${wall.is_open ? "open" : ""}`}
              pointerEvents="none"
            >
              {!wall.is_open && wall.kind !== "wall" && (
                <polygon
                  points={face}
                  style={{
                    fill: paint.face(wall),
                    fillOpacity: wall.kind === "window" ? 0.28 : 1,
                  }}
                />
              )}
              {!wall.is_open && wall.kind === "wall" && (
                <>
                  <polygon points={face} style={{ fill: paint.face(wall) }} />
                  <polygon
                    points={face}
                    style={{ fill: `url(#${paintId}-depth)` }}
                  />
                </>
              )}
              {end && (
                <polygon
                  points={end}
                  className="stone-end"
                  style={{ fill: paint.face(wall) }}
                />
              )}
              {cap && (
                <polygon
                  className="stone-crest"
                  points={cap}
                  style={{ fill: paint.face(wall) }}
                />
              )}
              {!cap && (
                <polyline points={points(wall.is_open ? bottom : crest)} />
              )}
              <title>{wall.name}</title>
            </g>
          ),
        })),
        ...state.objects
          .filter((obj) => !obj.carried_by && !obj.map_obstacle)
          .map((obj) => {
            const c = board.at(obj.position);
            const open = obj.condition === "open";
            const footprint = obj.cells.length ? obj.cells : [obj.position];
            const floor =
              obj.display_kind === "bridge" ||
              (obj.display_kind === "door" && open);
            return {
              depth: board.depth(obj.position),
              node: (
                <g
                  key={obj.id}
                  className={`combat-object ${obj.display_kind ?? "object"}${obj.id === objectId || targets.includes(obj.id) ? " selected" : ""}`}
                  role={pickObject ? "button" : undefined}
                  tabIndex={pickObject ? 0 : undefined}
                  aria-label={obj.name}
                  onClick={() =>
                    moving ? pickPoint?.(obj.position) : pickObject?.(obj)
                  }
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      if (moving) pickPoint?.(obj.position);
                      else pickObject?.(obj);
                    }
                  }}
                >
                  {floor ? (
                    footprint.map((p) => (
                      <polygon
                        key={pointKey(p)}
                        points={board.polygon(p, 3)}
                        onClick={(event) => {
                          if (moving) {
                            event.stopPropagation();
                            pickPoint?.(p);
                          }
                        }}
                      />
                    ))
                  ) : (
                    <rect
                      x={c.x - 9}
                      y={c.y - 14}
                      width={18}
                      height={21}
                      rx={3}
                    />
                  )}
                  <title>{obj.name}</title>
                </g>
              ),
            };
          }),
        ...state.units
          .filter(
            (unit) =>
              !unit.banished && !unit.dead && (unit.visible || unit.controlled),
          )
          .map((unit) => {
            const c = board.at(unit.position, unit.altitude),
              pct = unit.max_hp
                ? Math.max(0, Math.min(1, unit.hp / unit.max_hp))
                : 0;
            const motion = tokenFx[unit.id];
            const portrait = pieces.get(unit.id);
            const toward = motion?.toward
              ? {
                  x: board.at(motion.toward).x - c.x,
                  y: board.at(motion.toward).y - c.y,
                }
              : { x: 0, y: 0 };
            const len = Math.hypot(toward.x, toward.y) || 1;
            const anchor = board.at(unit.position);
            return {
              depth: board.depth(unit.position),
              node: (
                <g
                  key={unit.id}
                  data-piece={unit.id}
                  className={unitClass(unit)}
                  style={{ transform: `translate(${c.x}px,${c.y}px)` }}
                  role="button"
                  tabIndex={0}
                  aria-label={`${unit.name} ${unit.hp} 生命值`}
                  onClick={() => selectUnit?.(unit)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      selectUnit?.(unit);
                    }
                  }}
                >
                  <g
                    key={motion ? `${fx?.id}:${motion.kind}` : "still"}
                    className={motion ? "fx-" + motion.kind : undefined}
                    style={
                      motion
                        ? {
                            animationDelay: `${motion.delay}ms`,
                            ["--dx" as string]: `${(toward.x / len) * 14}px`,
                            ["--dy" as string]: `${(toward.y / len) * 14}px`,
                          }
                        : undefined
                    }
                  >
                    {unit.altitude > 0 && (
                      <line
                        className="air-anchor"
                        x1={0}
                        y1={5}
                        x2={anchor.x - c.x}
                        y2={anchor.y - c.y}
                      />
                    )}
                    <ellipse
                      className="token-shadow"
                      cy={4}
                      rx={24}
                      ry={9}
                      transform={`translate(${anchor.x - c.x} ${anchor.y - c.y})`}
                    />
                    <ellipse className="token-base" cy={2} rx={20} ry={8} />
                    {portrait && (
                      <g className="miniature">
                        <ellipse className="token-ring" cy={2} rx={20} ry={8} />
                        <image
                          href={portrait}
                          x={-28}
                          y={-55}
                          width={56}
                          height={56}
                          preserveAspectRatio="xMidYMax meet"
                        />
                        <rect
                          className="mini-hp-track"
                          x={-12}
                          y={12}
                          width={24}
                          height={3.5}
                          rx={1.75}
                        />
                        <rect
                          className="mini-hp"
                          x={-12}
                          y={12}
                          width={24 * pct}
                          height={3.5}
                          rx={1.75}
                        />
                      </g>
                    )}
                    {!portrait && (
                      <g transform="translate(0 -17)">
                        <circle className="token-ring" r={19} />
                        <circle
                          className="token-hp"
                          r={19}
                          strokeDasharray={`${pct * 119.4} 119.4`}
                          transform="rotate(-90)"
                        />
                        <circle className="token-body" r={15} />
                        <circle
                          className="token-shine"
                          r={14}
                          fill="url(#token-metal)"
                        />
                        <text y={4}>{labels.get(unit.id)}</text>
                      </g>
                    )}
                    {unit.altitude > 0 && (
                      <text className="combat-alt" y={portrait ? -57 : -25}>
                        ↑{unit.altitude}
                      </text>
                    )}
                  </g>
                  <title>
                    {unit.name} · {unit.hp}/{unit.max_hp} HP
                    {unit.altitude ? ` · 高度 ${unit.altitude} 尺` : ""}
                  </title>
                </g>
              ),
            };
          }),
      ]
        .sort((a, b) => a.depth - b.depth)
        .map((item) => item.node)}
      {fx && <FxLayer key={fx.id} batch={fx} board={board} paintId={paintId} />}
    </>
  );
}
const ELEMENT_COLORS: Record<string, string> = {
  fire: "#ff8a3d",
  cold: "#8fd8ff",
  lightning: "#fff27a",
  thunder: "#b7c4ff",
  radiant: "#ffe9a3",
  necrotic: "#9a7bd6",
  force: "#d7a8ff",
  psychic: "#ff9de3",
  acid: "#a8ef6c",
  poison: "#7fd16a",
  heal: "#8ff0a4",
  physical: "#ffe2c8",
  arcane: "#e6c6ff",
  slashing: "#ffe2c8",
  piercing: "#ffe2c8",
  bludgeoning: "#ffe2c8",
};
function FxLayer({
  batch,
  board,
  paintId,
}: {
  batch: FxBatch;
  board: ReturnType<typeof raisedBoard>;
  paintId: string;
}) {
  return (
    <g className="combat-fx" pointerEvents="none">
      {batch.items.map((item, i) => {
        const style = {
          animationDelay: `${item.delay}ms`,
          color:
            "element" in item
              ? (ELEMENT_COLORS[item.element] ?? ELEMENT_COLORS.arcane)
              : undefined,
        };
        if (item.kind === "area")
          return (
            <g key={i} className="fx-area" style={style}>
              {item.cells.map((cell) => (
                <polygon key={pointKey(cell)} points={board.polygon(cell, 2)} />
              ))}
            </g>
          );
        if (item.kind === "projectile") {
          const a = board.at(item.from),
            b = board.at(item.to),
            dx = b.x - a.x,
            dy = b.y - a.y,
            angle = (Math.atan2(dy, dx) * 180) / Math.PI;
          return (
            <g key={i} transform={`translate(${a.x},${a.y})`}>
              <g
                className={"fx-projectile " + item.style}
                style={{
                  ...style,
                  ["--tx" as string]: `${dx}px`,
                  ["--ty" as string]: `${dy}px`,
                }}
              >
                <g transform={`rotate(${angle})`}>
                  {item.style === "arrow" ? (
                    <>
                      <path d="M-16 0h22" className="shaft" />
                      <path d="M6-4l6 4-6 4z" className="head" />
                    </>
                  ) : (
                    <>
                      <path d="M-26 0h22" className="trail" />
                      <circle r={6} className="core" />
                      <circle r={13} fill={`url(#${paintId}-glow)`} />
                    </>
                  )}
                </g>
              </g>
            </g>
          );
        }
        const c = board.at("at" in item ? item.at : { x: 0, y: 0 });
        if (item.kind === "impact")
          return (
            <g key={i} transform={`translate(${c.x},${c.y})`}>
              <g
                className={"fx-impact" + (item.strong ? " strong" : "")}
                style={style}
              >
                <circle r={20} />
                {Array.from({ length: 8 }, (_, k) => (
                  <path key={k} d="M0-14v-9" transform={`rotate(${k * 45})`} />
                ))}
              </g>
            </g>
          );
        if (item.kind === "slash") {
          const from = board.at(item.from),
            angle = (Math.atan2(c.y - from.y, c.x - from.x) * 180) / Math.PI;
          return (
            <g
              key={i}
              transform={`translate(${c.x},${c.y}) rotate(${angle + 90})`}
            >
              <path className="fx-slash" style={style} d="M-18-14Q0 6 18-14" />
            </g>
          );
        }
        if (item.kind === "heal")
          return (
            <g key={i} transform={`translate(${c.x},${c.y})`}>
              <g
                className="fx-heal"
                style={{ ...style, color: ELEMENT_COLORS.heal }}
              >
                {[-12, -4, 6, 13].map((x, k) => (
                  <path
                    key={k}
                    d="M0-4v8M-4 0h8"
                    transform={`translate(${x},${(k % 2) * 6})`}
                    style={{ animationDelay: `${item.delay + k * 90}ms` }}
                  />
                ))}
                <circle r={18} />
              </g>
            </g>
          );
        return (
          <g
            key={i}
            transform={`translate(${c.x},${c.y - 26 - (item.lift ?? 0)})`}
          >
            <text className={"fx-text " + item.tone} style={style}>
              {item.text}
            </text>
          </g>
        );
      })}
    </g>
  );
}
