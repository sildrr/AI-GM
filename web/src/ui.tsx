/// <reference types="vite/client" />
import React from "react";
import { COMPANION_NAMES } from "./companion-options";
import {
  Axe,
  Cross,
  Crosshair,
  Eye,
  Flame,
  Hand,
  Info,
  Leaf,
  Music,
  ShieldPlus,
  Swords,
  UserRound,
  VenetianMask,
  WandSparkles,
} from "lucide-react";

/** Stable 32-bit hash, used to derive per-campaign decoration. */
export function hash(s: string) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** A small generated seal, so every campaign gets its own mark. */
export function Sigil({ seed }: { seed: string }) {
  const h = hash(seed);
  const n = 3 + ((h >>> 9) % 5);
  const turn = (h >>> 4) % 2 ? Math.PI / n : 0;
  const point = (i: number, r: number) => {
    const a = (i / n) * Math.PI * 2 - Math.PI / 2 + turn;
    return [50 + r * Math.cos(a), 50 + r * Math.sin(a)];
  };
  const ring = Array.from({ length: n }, (_, i) => point(i, 33));
  const step = n > 4 ? 2 : 1;
  return (
    <svg viewBox="0 0 100 100" aria-hidden="true">
      <g fill="none" stroke="currentColor">
        <circle cx="50" cy="50" r="46" strokeWidth="1.5" opacity=".55" />
        <circle
          cx="50"
          cy="50"
          r="40"
          strokeWidth="1"
          strokeDasharray="2 5"
          opacity=".5"
        />
        <polygon
          points={ring.map((p) => p.map((v) => v.toFixed(1)).join(",")).join(" ")}
          strokeWidth="2.5"
          strokeLinejoin="round"
        />
        {step > 1 &&
          ring.map((p, i) => {
            const q = ring[(i + step) % n];
            return (
              <line
                key={i}
                x1={p[0].toFixed(1)}
                y1={p[1].toFixed(1)}
                x2={q[0].toFixed(1)}
                y2={q[1].toFixed(1)}
                strokeWidth="1.2"
                opacity=".6"
              />
            );
          })}
        {(h >>> 7) % 2 === 0 && (
          <circle cx="50" cy="50" r="14" strokeWidth="1.5" opacity=".7" />
        )}
      </g>
      <circle cx="50" cy="50" r="5" fill="currentColor" />
    </svg>
  );
}

export function Emblem({
  seed,
  size = "md",
}: {
  seed: string;
  size?: "sm" | "md" | "lg";
}) {
  return (
    <span className={`emblem emblem-${size} tone-${hash(seed) % 5}`}>
      <Sigil seed={seed} />
    </span>
  );
}

const CLASS_ICONS: Record<string, React.ComponentType<{ size?: number }>> = {
  barbarian: Axe,
  bard: Music,
  cleric: Cross,
  druid: Leaf,
  fighter: Swords,
  monk: Hand,
  paladin: ShieldPlus,
  ranger: Crosshair,
  rogue: VenetianMask,
  sorcerer: Flame,
  warlock: Eye,
  wizard: WandSparkles,
};

const companionAvatars = import.meta.glob<string>("./assets/companions/*.webp", {
  eager: true, query: "?url", import: "default",
});

export function companionName(id?: string) {
  return id && Object.hasOwn(COMPANION_NAMES, id) ? COMPANION_NAMES[id] : undefined;
}

export function Portrait({
  name,
  index = 0,
  classId,
  size = "md",
  companionId,
  circle = false,
  human = false,
}: {
  name: string;
  index?: number;
  classId?: string;
  size?: "sm" | "md" | "lg";
  companionId?: string;
  circle?: boolean;
  human?: boolean;
}) {
  const ClassIcon = classId ? CLASS_ICONS[classId] : undefined;
  const companion = human ? undefined : companionName(companionId);
  const image = companionAvatars[`./assets/companions/${companionId}-${circle ? "circle" : "square"}.webp`];
  return (
    <span className={`portrait portrait-${size} color-${index % 4}${(companion || human) && circle ? " portrait-circle" : ""}`}>
      {human ? (
        <span role="img" aria-label="真人玩家头像"><UserRound size={size === "lg" ? 24 : size === "sm" ? 14 : 19} aria-hidden="true" /></span>
      ) : companion && image ? (
        <img src={image} alt={companion + " 头像"} />
      ) : name.slice(0, 1)}
      {ClassIcon && (
        <i aria-hidden="true">
          <ClassIcon size={size === "lg" ? 12 : 10} />
        </i>
      )}
    </span>
  );
}

export function Chip({
  tone = "",
  icon,
  title,
  children,
}: {
  tone?: string;
  icon?: React.ReactNode;
  title?: string;
  children: React.ReactNode;
}) {
  return (
    <span className={"chip " + tone} title={title}>
      {icon}
      {children}
    </span>
  );
}

export function ModalTitle({
  icon,
  title,
  children,
}: {
  icon: React.ReactNode;
  title: React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <header className="modal-head">
      <span className="modal-icon">{icon}</span>
      <div>
        <h2>{title}</h2>
        {children && <div className="modal-meta">{children}</div>}
      </div>
    </header>
  );
}

export function Hint({
  tone = "",
  children,
}: {
  tone?: string;
  children: React.ReactNode;
}) {
  return (
    <p className={"hint " + tone}>
      <Info size={14} />
      <span>{children}</span>
    </p>
  );
}

/** HP-style meter; colour follows how much is left. */
export function Meter({ value, max }: { value: number; max: number }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (value / max) * 100)) : 0;
  const tone = pct > 50 ? "good" : pct > 25 ? "low" : "critical";
  return (
    <div className={"meter " + tone}>
      <i style={{ width: pct + "%" }} />
    </div>
  );
}
