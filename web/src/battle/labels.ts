import labels from "../../../shared/battle-labels.json";
export const spellDetails = labels.spells as Record<
  string,
  {
    name: string;
    english: string;
    range_ft: number;
    shape: string;
    level: number;
    radius_ft?: number;
  }
>;
export const actionNames = labels.actions as Record<string, string>;
export const spellName = (id: string, fallback?: string) =>
  spellDetails[id]?.name || fallback || id;
export function deathStatus(unit: any): string {
  if (unit.hp > 0) return "";
  if (unit.dnd?.npc) return "失去战斗能力";
  const d = unit.dnd?.death || {};
  if (d.dead) return "死亡";
  if (d.stable) return "已稳定 · 仍为0 HP";
  return `濒死 · 成功 ${d.successes || 0}/3 · 失败 ${d.failures || 0}/3`;
}
export function ruleText(event: any): string {
  if (event.kind !== "rules") return event.text;
  let text = event.text;
  if (event.operation === "action" && actionNames[event.result?.action])
    text = text.replace(
      "执行 " + event.result.action,
      "执行" + actionNames[event.result.action],
    );
  for (const s of Object.values(spellDetails))
    text = text.split(s.english).join(s.name);
  return text;
}
