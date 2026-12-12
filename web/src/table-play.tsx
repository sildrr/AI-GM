import { useId, useState, type FormEvent, type ReactNode } from "react";
import { ChevronDown, ChevronUp, Hourglass, Moon, Sun, WandSparkles } from "lucide-react";
import "./table-play.css";
import { Pips, type ResourceRow } from "./resources";

type Slot = { remaining: number; max: number };
type SpellChoice = { id: string; name: string; rank: number };
type TargetChoices = {
  target_limit?: number;
  targets?: { id: string; name: string; hp: number; max_hp: number }[];
};
type Spell = SpellChoice & TargetChoices & {
  scope: "story" | "battle";
  story_allowed?: boolean;
  ready: boolean;
  always?: boolean;
  ritual: boolean;
  slots: number[];
  pact: boolean;
  feat_payments?: string[];
  skill_options?: { id: string; name: string }[];
  option_label?: string;
  targets_by_slot?: boolean;
  targets_optional?: boolean;
};
type Feature = TargetChoices & {
  id: string;
  name: string;
  scope: "story" | "battle" | "reference";
  available: boolean;
  options: SpellChoice[];
  option_label?: string | null;
};
type Preparation = {
  change_limit?: number | null;
  rest_id: string;
  limit: number;
  choices: SpellChoice[];
  prepared: string[];
};
type Recovery = { id: string; name: string; limit: number; slots: Record<string, number> };
export type TableProfile = {
  slots: Record<string, Slot>;
  spells: Spell[];
  features: Feature[];
  resources: { id: string; name: string; remaining: number; maximum: number }[];
  preparation: Preparation | null;
  recovery: Recovery | null;
  recovery_rest: string | null;
};
export type TableRestState = {
  short_left: number;
  short_limit: number;
  can_propose: boolean;
  can_vote: boolean;
  reason: string;
  long_reason: string;
  dice: { id: string; name: string; maximum: number; suggested?: number }[];
  feat_targets?: {id:string;name:string;choices:Record<string,number>}[];
  eligible_targets?: {id:string;name:string}[];
  vote: {
    id: string;
    kind: "short" | "long";
    ready: boolean;
    can_cancel: boolean;
    players: { name: string; accepted: boolean }[];
  } | null;
};
export type StoryPowerState = {
  id: string;
  name: string;
  actor_id: string;
  status: "ruling" | "checking" | "narration";
  can_retry: boolean;
  can_cancel: boolean;
};
type Character = {
  id: string;
  name: string;
  hp: number;
  can_control: boolean;
  mode: "ai" | "human";
  control_version: number;
  table?: TableProfile;
};
type Send = (path: string, body: object) => Promise<boolean>;

export function TableDock({ roomId, rest, job, children }: {
  roomId: string; rest: TableRestState; job?: StoryPowerState | null; children: ReactNode;
}) {
  const panelId = useId();
  const preference = "ember-table-collapsed:" + roomId;
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return window.localStorage.getItem(preference) === "true";
    } catch {
      return false;
    }
  });
  function toggle() {
    setCollapsed(!collapsed);
    try {
      window.localStorage.setItem(preference, String(!collapsed));
    } catch {
      // The panel still works when the browser disables local storage.
    }
  }
  return <section className="table-dock" aria-label="休息与能力面板">
    <button type="button" className="table-dock-toggle" aria-controls={panelId}
      aria-expanded={!collapsed} onClick={toggle}>
      <span>队伍休息与角色能力</span>
      {rest.vote && <span className="table-dock-badge">{rest.vote.ready ? "等待队友确认" : "休息待确认"}</span>}
      {job && <span className="table-dock-badge">{job.name} · {job.status === "checking" ? "等待检定" : job.status === "ruling" ? "待裁定" : "待叙述"}</span>}
      <span className="table-dock-command">{collapsed ? "展开" : "收起"}{collapsed ? <ChevronUp size={15} /> : <ChevronDown size={15} />}</span>
    </button>
    <div className="table-play" id={panelId} hidden={collapsed}>{children}</div>
  </section>;
}

/** Party members as the rest panel needs them: what each rest gives back. */
export type RestMember = { id: string; name: string; resource_rows?: ResourceRow[]; dnd?: { class_id?: string; slots?: Record<string, { max: number }> } };

function restGains(party: RestMember[], kind: "short" | "long") {
  const rows: { who: string; what: string }[] = [];
  for (const m of party) {
    for (const r of m.resource_rows ?? []) {
      const short = r.recovery?.short;
      if (kind === "long") rows.push({ who: m.name, what: r.name });
      else if (short) rows.push({ who: m.name, what: `${r.name} ${short === "full" ? "回满" : "+" + short}` });
    }
    const caster = Object.values(m.dnd?.slots ?? {}).some((v) => v.max > 0);
    if (caster && (kind === "long" || m.dnd?.class_id === "warlock"))
      rows.push({ who: m.name, what: m.dnd?.class_id === "warlock" ? "契约法术位" : "法术位" });
  }
  return rows;
}

function RestCard({ kind, hours, gains, extra, disabled, title, onClick, children }: {
  kind: "short" | "long"; hours: number; gains: { who: string; what: string }[]; extra: string[];
  disabled: boolean; title: string; onClick: () => void; children?: ReactNode;
}) {
  return <div className={"rest-card " + kind}>
    <div className="rest-card-head">
      <span className="rest-card-icon">{kind === "short" ? <Hourglass size={18} /> : <Sun size={18} />}</span>
      <div><strong>{kind === "short" ? "短休" : "长休"}</strong><small>{hours} 小时</small></div>
      {children}
    </div>
    <ul className="rest-gains">
      {extra.map((text) => <li key={text} className="all">{text}</li>)}
      {[...new Set(gains.map((g) => g.who))].map((who) =>
        <li key={who}><b>{who}</b>{gains.filter((g) => g.who === who).map((g) => g.what).join("、")}</li>)}
    </ul>
    <button disabled={disabled} title={title} onClick={onClick}>{kind === "short" ? <Hourglass size={13} /> : <Sun size={13} />}{kind === "short" ? "短休" : "长休"}</button>
  </div>;
}

export function RestPanel({ rest, pending, send, party = [] }: { rest: TableRestState; pending: boolean; send: Send; party?: RestMember[] }) {
  const [dice, setDice] = useState<Record<string, number>>({});
  const [featTargets,setFeatTargets]=useState<Record<string,Record<string,string[]>>>({});
  const vote = rest.vote;
  const blocked = pending || Boolean(rest.reason);
  const selectedDice = (entry: TableRestState["dice"][number]) =>
    Math.min(entry.maximum, dice[entry.id] ?? entry.suggested ?? 0);
  const diceFields = Object.fromEntries(rest.dice
    .filter((entry) => selectedDice(entry) > 0)
    .map((entry) => [entry.id, selectedDice(entry)]));
  const showDice = rest.can_vote && rest.dice.length > 0 &&
    (vote ? vote.kind === "short" && !vote.ready : rest.can_propose && rest.short_left > 0);
  async function propose(kind: "short" | "long") {
    if (await send("/rest", { kind, hit_dice: kind === "short" ? diceFields : {},feat_targets:featTargets })) {
      setDice({});
      setFeatTargets({});
    }
  }
  async function confirm(accept: boolean) {
    if (!vote) return;
    const hit_dice = accept && vote.kind === "short" ? diceFields : {};
    if (await send("/rest/vote", { rest_id: vote.id, accept, hit_dice,feat_targets:featTargets })) {
      setDice({});
      setFeatTargets({});
    }
  }
  return <section className="table-rest" aria-label="队伍休息">
    <div className="table-rest-header">
      <h3><Moon size={15} /> 队伍休息</h3>
      <span className="table-muted rest-count" aria-label={`短休剩余 ${rest.short_left} / ${rest.short_limit}`}>
        短休 <Pips remaining={rest.short_left} maximum={rest.short_limit} shape="dot" /> {rest.short_left} / {rest.short_limit}
      </span>
    </div>
    {!vote && rest.can_vote && <div className="rest-cards">
      <RestCard kind="short" hours={1} gains={restGains(party, "short")} extra={["消耗生命骰回复 HP"]}
        disabled={blocked || !rest.can_propose || !rest.short_left}
        title={rest.reason || "发起即确认，世界时间推进 1 小时"} onClick={() => propose("short")} />
      <RestCard kind="long" hours={8} gains={restGains(party, "long")} extra={["全员 HP 回满", "生命骰回满"]}
        disabled={blocked || !rest.can_propose || Boolean(rest.long_reason)}
        title={rest.long_reason || "发起即确认，世界时间推进 8 小时"} onClick={() => propose("long")} />
    </div>}
    {rest.can_vote&&!vote?.ready&&rest.feat_targets?.map(source=>
      <details key={source.id}><summary>{source.name} · 休息专长目标</summary>
        {Object.entries(source.choices).map(([feat,maximum])=>{
          const chosen=featTargets[source.id]?.[feat];
          return <label key={feat}>{({musician:"音乐家","inspiring-leader":"领袖之证",chef:"大厨"} as Record<string,string>)[feat]}（最多 {maximum} 位）
            <select multiple value={chosen??[]} disabled={blocked} onChange={event=>{
              const values=Array.from(event.target.selectedOptions,option=>option.value);
              if(values.length<=maximum)setFeatTargets(previous=>({...previous,[source.id]:{...previous[source.id],[feat]:values}}));
            }}>
              {rest.eligible_targets?.filter(target=>feat!=="musician"||target.id!==source.id)
                .map(target=><option key={target.id} value={target.id}>{target.name}</option>)}
            </select>
          </label>;
        })}
      </details>
    )}
    {showDice && <div className="table-dice">
      {rest.dice.map((entry) => <label key={entry.id}>
        {rest.dice.length > 1 && entry.name + " "}消耗生命骰恢复 HP
        <select value={selectedDice(entry)} disabled={blocked} onChange={(event) =>
          setDice((previous) => ({ ...previous, [entry.id]: Number(event.target.value) }))}>
          {Array.from({ length: entry.maximum + 1 }, (_, i) =>
            <option key={i} value={i}>{i ? `${i} 枚` : "0 枚 · 不恢复 HP"}</option>)}
        </select>
      </label>)}
    </div>}
    {vote && <div className="table-confirm" aria-live="polite">
      <p>{vote.kind === "short" ? "短休" : "长休"}待全员确认</p>
      <ul className="table-tags" aria-label="玩家确认进度">
        {vote.players.map((player, index) => <li key={index}>
          {player.name} · {player.accepted ? "已确认" : "待确认"}
        </li>)}
      </ul>
      <div className="table-actions">
        {rest.can_vote && !vote.ready && <button disabled={blocked} onClick={() => confirm(true)}>确认休息</button>}
        {vote.can_cancel && <button disabled={pending} onClick={() => confirm(false)}>
          {vote.ready ? "撤回确认" : "不同意休息"}
        </button>}
      </div>
    </div>}
    {rest.can_vote && (rest.reason || (!vote && rest.long_reason)) &&
      <p className="table-muted">{rest.reason || rest.long_reason}</p>}
  </section>;
}

function PreparePanel({ actor, preparation, pending, send }: {
  actor: Character; preparation: Preparation; pending: boolean; send: Send;
}) {
  const [selected, setSelected] = useState(preparation.prepared);
  const changed = selected.length !== preparation.prepared.length ||
    selected.some((key) => !preparation.prepared.includes(key));
  const replacements = Math.max(
    preparation.prepared.filter(key => !selected.includes(key)).length,
    selected.filter(key => !preparation.prepared.includes(key)).length,
  );
  return <fieldset className="table-inline-form">
    <legend>准备法术 · {selected.length} / {preparation.limit}</legend>
    {preparation.change_limit != null && <p className="table-muted">本次可替换 {preparation.change_limit} 道法术。</p>}
    {preparation.choices.length === 0 && <p className="table-muted">还没有可准备的法术。</p>}
    <div className="table-choices">
      {preparation.choices.map((spell) => {
        const checked = selected.includes(spell.id);
        return <label key={spell.id}>
          <input type="checkbox" checked={checked} disabled={pending || (!checked && selected.length >= preparation.limit)}
            onChange={() => setSelected((old) => checked ? old.filter((id) => id !== spell.id) : [...old, spell.id])} />
          {spell.name} <small>{spell.rank} 环</small>
        </label>;
      })}
    </div>
    <button disabled={pending || selected.length > preparation.limit ||
      (preparation.change_limit != null && replacements > preparation.change_limit)} onClick={() =>
      send("/prepare", { actor_id: actor.id, rest_id: preparation.rest_id, spells: selected })}>
      {changed ? "确认准备法术" : "保留当前准备"}
    </button>
  </fieldset>;
}

function RecoverPanel({ actor, recovery, restId, pending, send }: {
  actor: Character; recovery: Recovery; restId: string; pending: boolean; send: Send;
}) {
  const [counts, setCounts] = useState<Record<string, number>>({});
  const ranks = Object.entries(counts).flatMap(([rank, count]) => Array.from({length: count}, () => Number(rank)));
  const total = ranks.reduce((sum, rank) => sum + rank, 0);
  return <fieldset className="table-inline-form">
    <legend>{recovery.name} · 恢复环阶 {total} / {recovery.limit}</legend>
    <div className="table-choices">
      {Object.entries(recovery.slots).map(([rank, count]) => <label key={rank}>
        {rank} 环
        <select aria-label={rank + "环恢复数量"} value={counts[rank] || 0} disabled={pending}
          onChange={(e) => setCounts((old) => ({ ...old, [rank]: Number(e.target.value) }))}>
          {Array.from({length: count + 1}, (_, i) => <option key={i} value={i}>{i}</option>)}
        </select>
      </label>)}
    </div>
    <button disabled={pending || !total || total > recovery.limit} onClick={() =>
      send("/recover-slots", { actor_id: actor.id, rest_id: restId, ranks })}>
      恢复选中的法术位
    </button>
  </fieldset>;
}

type Selected = { kind: "spell"; value: Spell } | { kind: "feature"; value: Feature };

function PowerForm({ actor, selected, pending, send, onClose }: {
  actor: Character; selected: Selected; pending: boolean; send: Send; onClose: () => void;
}) {
  const spell = selected.kind === "spell" ? selected.value : null;
  const feature = selected.kind === "feature" ? selected.value : null;
  const [payment, setPayment] = useState(spell?.slots[0]?.toString() ||
    spell?.feat_payments?.[0] || (spell?.ritual && spell.rank > 0 ? "ritual" : "0"));
  const [option, setOption] = useState(feature?.options[0]?.id || "");
  const [targetIds, setTargetIds] = useState<string[]>([]);
  const [description, setDescription] = useState("");
  const targetLimit = spell?.targets_by_slot ? Math.max(1, Number(payment) - 1) : selected.value.target_limit || 0;
  const targetChoices = selected.value.targets;
  const targetLabel = feature || spell?.skill_options || spell?.targets_optional ? "目标" : "治疗目标";
  const invalidTargets = (!!targetLimit && !targetIds.length && !spell?.targets_optional) || targetIds.length > targetLimit;
  const missingSkill = !!spell?.skill_options?.length && !option;
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending || !description.trim() || invalidTargets || missingSkill) return;
    const ok = await send("/story-power", {
      actor_id: actor.id, version: actor.control_version, kind: selected.kind,
      power_id: selected.value.id, slot: /^\d+$/.test(payment) ? Number(payment) : 0,
      payment: payment.startsWith("feat.") ? payment : null,
      ritual: payment === "ritual", option: option || null, description: description.trim(),
      ...(targetLimit ? { target_ids: targetIds } : {}),
    });
    if (ok) onClose();
  }
  return <form className="table-inline-form" onSubmit={submit}>
    <header><strong>{selected.value.name}</strong><button type="button" onClick={onClose}>取消</button></header>
    {spell && (spell.rank > 0 || spell.ritual) && <label>施法方式
      <select value={payment} onChange={(event) => setPayment(event.target.value)}>
        {spell.rank === 0 && <option value="0">戏法 · 免费</option>}
        {spell.slots.map((slot) => <option key={slot} value={slot}>{slot} 环{spell.pact ? "契约位" : "法术位"}</option>)}
        {spell.ritual && <option value="ritual">仪式 · 免费</option>}
        {spell.feat_payments?.map(value=><option value={value} key={value}>
          {value==="feat.ritual-caster.quick"?"快速仪式":"专长免费施法"}
        </option>)}
      </select>
    </label>}
    {feature && feature.options.length > 0 && <label>{feature.option_label || "选择法术"}
      <select value={option} onChange={(event) => setOption(event.target.value)}>
        {feature.options.map((choice) => <option key={choice.id} value={choice.id}>{choice.name}{feature.option_label ? "" : " · " + choice.rank + " 环"}</option>)}
      </select>
    </label>}
    {targetLimit === 1 && <label>{targetLabel}
      <select value={targetIds[0] || ""} onChange={event => setTargetIds(event.target.value ? [event.target.value] : [])}>
        <option value="">请选择</option>
        {targetChoices?.map(target => <option key={target.id} value={target.id}>{target.name} · HP {target.hp}/{target.max_hp}</option>)}
      </select>
    </label>}
    {!!spell?.skill_options?.length && <label>{spell.option_label || "受助技能"}
      <select value={option} onChange={event => setOption(event.target.value)}>
        <option value="">请选择</option>
        {spell.skill_options.map(skill => <option key={skill.id} value={skill.id}>{skill.name}</option>)}
      </select>
    </label>}
    {targetLimit > 1 && <fieldset className="table-choices">
      <legend>{targetLabel}（最多 {targetLimit} 名）</legend>
      {spell?.targets_optional && <p>施术者自动获得效果，可选额外队友。</p>}
      {targetChoices?.map(target => {
        const checked = targetIds.includes(target.id);
        return <label key={target.id}>
          <input type="checkbox" checked={checked} disabled={!checked && targetIds.length >= targetLimit}
            onChange={() => setTargetIds(previous => checked ? previous.filter(id => id !== target.id) : [...previous, target.id])} />
          {target.name} · HP {target.hp}/{target.max_hp}
        </label>;
      })}
    </fieldset>}
    <textarea aria-label="剧情能力用法" placeholder={spell?.id === "light"
      ? "写明要触碰并点亮的物件，以及打算用它照哪里。"
      : "描述目标、想做什么，并写明需要 DM 判断的细节。"}
      value={description} maxLength={4000} onChange={(event) => setDescription(event.target.value)} />
    <button className="primary" disabled={pending || !description.trim() || invalidTargets || missingSkill} type="submit">交给 DM 裁定</button>
  </form>;
}

export function TableProfilePanel({ actor, job, busy, pending, canUse, send, error }: {
  actor?: Character; job: StoryPowerState | null | undefined; busy: boolean; pending: boolean;
  canUse: boolean; send: Send; error?: string;
}) {
  const [selection, setSelection] = useState<{ kind: Selected["kind"]; id: string } | null>(null);
  const table = actor?.table;
  const blocked = !canUse || !actor?.can_control || actor.mode !== "human" || actor.hp <= 0;
  const spell = selection?.kind === "spell" ? table?.spells.find((row) => row.id === selection.id) : undefined;
  const feature = selection?.kind === "feature" ? table?.features.find((row) => row.id === selection.id) : undefined;
  const selected = spell ? { kind: "spell" as const, value: spell } : feature ? { kind: "feature" as const, value: feature } : null;
  return <section className="table-profile" aria-label="主界面角色能力">
    {job && <div className="table-confirm" role="status">
      <strong>{job.name}</strong> · {job.status === "checking" ? "等待检定" : busy
        ? (job.status === "ruling" ? "DM 正在裁定" : "DM 正在叙述")
        : (job.status === "ruling" ? "裁定待重试" : "资源与骰点已保存，叙述待重试")}
      {!busy && error && <p className="table-muted">{error}</p>}
      {!busy && job.can_retry && <div className="table-actions">
        <button disabled={pending} onClick={() => send("/story-power/retry", { job_id: job.id })}>继续裁定</button>
        {job.can_cancel && <button disabled={pending} onClick={() => send("/story-power/cancel", { job_id: job.id })}>取消请求</button>}
      </div>}
    </div>}
    {actor && table && <>
      <h3><WandSparkles size={15} /> {actor.name}</h3>
      <div className="table-stat-row"><span>法术位</span><ul className="table-tags">
        {Object.entries(table.slots).length === 0 && <li>无</li>}
        {Object.entries(table.slots).map(([rank, slot]) =>
          <li key={rank}>{rank} 环 <strong>{slot.remaining} / {slot.max}</strong></li>)}
      </ul></div>
      <div className="table-stat-row"><span>职业资源</span><ul className="table-tags">
        {!table.resources.length && <li>无</li>}
        {table.resources.map((pool) => <li key={pool.id}>{pool.name} <strong>{pool.remaining} / {pool.maximum}</strong></li>)}
      </ul></div>
      <div className="table-stat-row"><span>法术</span><ul className="table-tags">
        {!table.spells.length && <li>无</li>}
        {table.spells.map((row) => {
          const label = <>{row.name} <small>{row.rank ? row.rank + " 环" : "戏法"}{row.scope === "battle" ? (row.story_allowed ? " · 战斗／剧情" : " · 战斗") : ""}{!row.ready && row.ritual ? " · 仪式" : ""}{row.always ? " · 常备" : ""}</small></>;
          return <li key={row.id}>{row.scope === "story" || row.story_allowed ?
            <button disabled={blocked || !(row.ritual || row.slots.length || row.feat_payments?.length || (row.rank === 0 && row.ready))}
              onClick={() => setSelection({ kind: "spell", id: row.id })}>{label}</button> : label}</li>;
        })}
      </ul></div>
      <div className="table-stat-row"><span>职业特殊动作</span><ul className="table-tags">
        {!table.features.length && <li>无</li>}
        {table.features.map((row) => <li key={row.id}>{row.scope === "story"
          ? <button disabled={blocked || !row.available} onClick={() => setSelection({ kind: "feature", id: row.id })}>{row.name}</button>
          : <>{row.name} <small>{row.scope === "battle" ? "战斗" : "规则条目"}{row.available ? "" : " · 资源不足"}</small></>}</li>)}
      </ul></div>
      {selected && !blocked && <PowerForm key={selected.value.id} actor={actor} selected={selected} pending={pending}
        send={send} onClose={() => setSelection(null)} />}
      {table.preparation && <PreparePanel key={table.preparation.rest_id + ":" + table.preparation.prepared.join(",")}
        actor={actor} preparation={table.preparation} pending={pending || busy || !!job} send={send} />}
      {table.recovery && table.recovery_rest && <RecoverPanel key={table.recovery_rest}
        actor={actor} recovery={table.recovery} restId={table.recovery_rest} pending={pending || busy} send={send} />}
    </>}
  </section>;
}
