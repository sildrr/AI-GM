import { Hourglass, Moon } from "lucide-react";
import "./resources.css";

/** How a resource comes back. `short` is "full", a count, or 0 (long rest only). */
export type Recovery = { short: "full" | number; long?: boolean } | null | undefined;
export type ResourceRow = {
  id: string;
  name: string;
  remaining: number;
  maximum?: number | null;
  recovery?: Recovery;
};

export function RestBadge({ recovery, compact = false }: { recovery: Recovery | "short" | "long"; compact?: boolean }) {
  if (!recovery) return null;
  const short = recovery === "short" ? "full" : recovery === "long" ? 0 : recovery.short;
  const label = short === "full" ? "短休回满" : short ? `短休 +${short}` : "长休恢复";
  return (
    <span className={"rest-badge " + (short ? "short" : "long")} title={label}>
      {short ? <Hourglass size={11} /> : <Moon size={11} />}
      {!compact && label}
    </span>
  );
}

/** Up to 10 pips; larger pools fall back to a bar so the row never wraps wildly. */
export function Pips({ remaining, maximum, shape = "diamond" }: { remaining: number; maximum: number; shape?: "diamond" | "hex" | "dot" }) {
  if (maximum > 10)
    return (
      <span className="pip-bar" aria-hidden="true">
        <i style={{ width: `${Math.max(0, Math.min(100, (remaining / maximum) * 100))}%` }} />
      </span>
    );
  return (
    <span className={"pips " + shape} aria-hidden="true">
      {Array.from({ length: maximum }, (_, i) => (
        <i key={i} className={i < remaining ? "on" : ""} />
      ))}
    </span>
  );
}

export function ResourceGrid({ rows }: { rows: ResourceRow[] }) {
  if (!rows.length) return null;
  return (
    <div className="resource-grid">
      {rows.map((row) => {
        const max = row.maximum ?? row.remaining;
        return (
          <div className={"resource-card" + (row.remaining ? "" : " spent")} key={row.id} aria-label={`${row.name} ${row.remaining}/${max}`}>
            <div>
              <strong>{row.name}</strong>
              <RestBadge recovery={row.recovery} />
            </div>
            <div>
              <Pips remaining={row.remaining} maximum={max} />
              <b>
                {row.remaining}
                <small>/{max}</small>
              </b>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function SlotTrack({
  slots,
  recovery,
}: {
  slots: Record<string, { max: number; remaining: number }>;
  recovery: "short" | "long";
}) {
  const ranks = Object.entries(slots).filter(([, v]) => v.max > 0);
  if (!ranks.length) return null;
  return (
    <div className="slot-track">
      <div className="slot-track-head">
        <span>法术位</span>
        <RestBadge recovery={recovery} />
      </div>
      {ranks.map(([rank, v]) => (
        <div className={"slot-rank" + (v.remaining ? "" : " spent")} key={rank} aria-label={`${rank}环法术位 ${v.remaining}/${v.max}`}>
          <span className="slot-rank-label">{rank}<small>环</small></span>
          <Pips remaining={v.remaining} maximum={v.max} shape="hex" />
          <b>
            {v.remaining}
            <small>/{v.max}</small>
          </b>
        </div>
      ))}
    </div>
  );
}
