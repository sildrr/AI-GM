import {CommonActions} from "./common-actions";
import React, { useState, useEffect, type FormEvent } from "react";
import { requestId } from "./request-id";
import {FeatureActions} from "./class-abilities";
import { InventoryPanel } from "./inventory";
import "./progression.css";
import {RulesLibrary, RuleChoices, SpellAcquisition} from "./rules-content";
import {
  BookOpen,
  Flame,
  Shield,
  Swords,
  Dices,
  ArrowUpRight,
  Check,
  LoaderCircle,
  ChevronRight,
  Plus,
  Heart,
  ScrollText,
  Search,
  Backpack,
  WandSparkles,
  TrendingUp,
  Activity,
  ArrowLeft,
  Zap,
  Footprints,
  Gauge,
} from "lucide-react";
import { Chip, Hint, ModalTitle } from "./ui";
import { ResourceGrid, SlotTrack, type ResourceRow } from "./resources";

type C = {
  id: string;
  name: string;
  role: string;
  persona?: string;
  hp: number;
  max_hp: number;
  ac: number;
  conditions: string[];
  owner: string | null;
  mode: string;
  can_control?: boolean;
  feature_options?: any[];
  common_actions?: any[];
  can_manage_ai?: boolean;
  can_confirm_level?: boolean;
  dnd?: any;
  rules_content?: any;
  resource_rows?: ResourceRow[];
};
type Props = { room: any; onChange: () => Promise<unknown> };
const ATTR = "SRD 5.2.1 · CC BY 4.0";
async function request(path: string, body?: unknown) {
  const r = await fetch("/api" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok)
    throw Error(typeof data.detail === "string" ? data.detail : "规则参数无效");
  return data;
}
function useCatalog() {
  const [data, setData] = useState<any>(null),
    [error, setError] = useState("");
  useEffect(() => {
    request("/dnd/catalog")
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);
  return { data, error };
}
function useCommand(room: any, onChange: () => Promise<unknown>) {
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState(""),
    [error, setError] = useState("");
  async function run(command: any) {
    if (busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const r = await request("/rooms/" + room.id + "/dnd/command", {
        request_id: requestId(),
        command,
      });
      await onChange();
      setMessage(
        r.ruling_required
          ? "操作已记录，特殊效果等待主持确认。"
          : "规则结算已记录到冒险日志。",
      );
      return r;
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { run, busy, message, error };
}
function Feedback({
  state,
}: {
  state: { busy: boolean; error: string; message: string };
}) {
  return (
    <>
      {state.error && (
        <p className="rule-error" role="alert">
          {state.error}
        </p>
      )}
      {state.message && (
        <p className="rule-success" role="status">
          <Check size={13} />
          {state.message}
        </p>
      )}
    </>
  );
}
function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  children: React.ReactNode;
}) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {children}
      </select>
    </label>
  );
}

export function DndCampaign({
  room,
  onChange,
  onCombat,
  onReference,
}: Props & { onCombat: () => void; onReference: () => void }) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const current = room.combat?.active
    ? ([...room.characters, ...room.combat.enemies] as C[]).find(
        (c) => c.id === room.combat.order[room.combat.index],
      )
    : null;
  return (
    <section className="dnd-campaign">
      {room.ruleset !== "dnd2024" ? (
        <div className="upgrade-card">
          {room.is_host && (
            <button
              className="primary full"
              disabled={busy || room.busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await request("/rooms/" + room.id + "/dnd/upgrade", {});
                  await onChange();
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              <Flame size={14} />
              升级到 2024 规则
            </button>
          )}
          <Hint>
            {room.is_host
              ? "升级会保留现有 HP 与故事，之后请在角色卡核对属性与装备。"
              : "此战役尚未启用 2024 规则，需由主持者升级。"}
          </Hint>
        </div>
      ) : (
        <button
          className={"tool-button combat-entry " + (current ? "in-combat" : "")}
          onClick={onCombat}
        >
          <Swords size={17} />
          <span>
            <strong>{current ? "轮到 " + current.name : "战斗"}</strong>
            {current && <small>第 {room.combat.round} 轮</small>}
          </span>
          <ChevronRight size={15} />
        </button>
      )}
      <button className="tool-button reference-entry" onClick={onReference}>
        <BookOpen size={17} />
        <span>
          <strong>规则书</strong>
        </span>
        <ChevronRight size={15} />
      </button>
      {error && <p className="rule-error">{error}</p>}
    </section>
  );
}

export function DndReference() {
  const { data, error } = useCatalog();
  const [q, setQ] = useState(""),
    [section, setSection] = useState(""),
    [results, setResults] = useState<any[]>([]),
    [page, setPage] = useState<any>(null),
    [busy, setBusy] = useState(false),
    [err, setErr] = useState("");
  async function search(query = q, category = section) {
    setBusy(true);
    setErr("");
    try {
      const r = await request(
        "/dnd/reference?" +
          new URLSearchParams({ q: query, section: category }),
      );
      setResults(r.results);
      setPage(null);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function read(n: number) {
    setBusy(true);
    try {
      setPage(await request("/dnd/reference/" + n));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void search("", "playing");
  }, []);
  return (
    <>
      <ModalTitle icon={<BookOpen size={19} />} title="规则书">
        <Chip tone="gold">D&D 2024</Chip>
        <Chip>SRD 5.2.1</Chip>
      </ModalTitle>
      <RulesLibrary />
      <form
        className="rule-search"
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <span className="input-icon">
          <Search size={15} />
          <input
            aria-label="搜索规则"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="中文术语或英文原名：专注、长休、Fireball…"
          />
        </span>
        <select
          aria-label="规则章节"
          value={section}
          onChange={(e) => {
            setSection(e.target.value);
            void search(q, e.target.value);
          }}
        >
          <option value="">全部章节</option>
          {data?.sections.map((s: any) => (
            <option key={s.id} value={s.id}>
              {s.label} · p.{s.page}
            </option>
          ))}
        </select>
        <button className="primary" disabled={busy}>
          <Search size={15} />
          查阅
        </button>
      </form>
      <div className="rule-topics">
        {["专注", "长休", "疲乏", "精通", "施法", "火球"].map((t) => (
          <button
            key={t}
            onClick={() => {
              setQ(t);
              void search(t, "");
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {(error || err) && <p className="rule-error">{error || err}</p>}
      {busy && (
        <div className="rule-loading">
          <LoaderCircle size={17} className="spin" />
          检索中…
        </div>
      )}
      {page ? (
        <article className="source-page">
          <div>
            <button className="text-button" onClick={() => setPage(null)}>
              <ArrowLeft size={13} />
              返回结果
            </button>
            <span>
              {page.section_label} · 第 {page.page} 页
            </span>
          </div>
          <pre>{page.text}</pre>
          <a
            href={"/api/dnd/source#page=" + page.page}
            target="_blank"
            rel="noreferrer"
          >
            查看原版 PDF <ArrowUpRight size={13} />
          </a>
        </article>
      ) : (
        <div className="rule-results">
          {results.map((r) => (
            <button key={r.page} onClick={() => read(r.page)}>
              <span>
                {r.label}
                <b>p.{r.page}</b>
              </span>
              <p>{r.snippet}</p>
              <small>
                阅读全文 <ChevronRight size={12} />
              </small>
            </button>
          ))}
          {!busy && !results.length && (
            <p className="empty-line">没有匹配内容，可尝试英文名称或更换章节。</p>
          )}
        </div>
      )}
      <footer className="rules-attribution">
        {data?.attribution || ATTR}
        <a
          href="https://www.dndbeyond.com/srd"
          target="_blank"
          rel="noreferrer"
        >
          官方来源 ↗
        </a>
      </footer>
    </>
  );
}

export function DndSheet({
  character: c,
  room,
  onChange,
  hostControls = false,
}: Props & { character: C; hostControls?: boolean }) {
  const { data, error } = useCatalog();
  const cmd = useCommand(room, onChange);
  const [tab, setTab] = useState("stats"),
    [skill, setSkill] = useState("perception"),
    [dc, setDc] = useState(15),
    [adv, setAdv] = useState("normal"),
    [hpDice, setHpDice] = useState(1),
    [amount, setAmount] = useState(5),
    [condition, setCondition] = useState("prone"),
    [item, setItem] = useState(""),
    [weapon, setWeapon] = useState(""),
    [armor, setArmor] = useState(""),
    [prepared, setPrepared] = useState<string[]>([]),
    [xp, setXp] = useState(100),
    [ruling, setRuling] = useState(""),
    [sourcePage, setSourcePage] = useState(87),
    [abilityRuling, setAbilityRuling] = useState("none");
  const s = c.dnd;
  useEffect(() => {
    if (s) {
      setArmor(s.armor);
      setWeapon(s.weapons[0] || "");
      setPrepared(s.prepared || []);
    }
  }, [c.id, s?.armor, s?.weapons?.join(), s?.prepared?.join()]);
  if (!s)
    return (
      <Hint>战役尚未启用 2024 角色规则，请主持者在队伍面板升级。</Hint>
    );
  const canPlay = (!!c.can_control && c.mode === "human") || !!c.can_manage_ai;
  const blocked = cmd.busy || room.busy || room.paused;
  function run(command: any) {
    return cmd.run({ ...command, actor_id: c.id });
  }
  const mods = (key: string) => Math.floor((s.abilities[key] - 10) / 2);
  return (
    <section className="dnd-sheet">
      <div className="sheet-edition">
        <span>
          <Flame size={13} />
          2024 规则卡
        </span>
        <span>
          熟练 +{s.proficiency} · {data?.species[s.species] || s.species} ·{" "}
          {data?.backgrounds[s.background]?.name || s.background}
        </span>
      </div>
      {!hostControls && <nav className="rule-tabs">
        {(
          [
            ["stats", "属性与状态", Activity],
            ["gear", "装备与物品", Backpack],
            ["magic", "法术与资源", WandSparkles],
            ["growth", "角色成长", TrendingUp],
          ] as const
        ).map(([k, v, Icon]) => (
          <button
            key={k}
            className={tab === k ? "active" : ""}
            onClick={() => setTab(k)}
          >
            <Icon size={14} />
            {v}
          </button>
        ))}
      </nav>}
      {(tab === "stats" || hostControls) && (
        <>
          {!hostControls && <><div className="ability-grid">
            {Object.entries(
              data?.abilities || {
                str: "力量",
                dex: "敏捷",
                con: "体质",
                int: "智力",
                wis: "感知",
                cha: "魅力",
              },
            ).map(([k, v]) => (
              <div key={k}>
                <span>
                  {String(v)} <small>{k.toUpperCase()}</small>
                </span>
                <strong>{s.abilities[k]}</strong>
                <b>
                  {mods(k) >= 0 ? "+" : ""}
                  {mods(k)}
                </b>
              </div>
            ))}
          </div>
          <div className="rule-stat-strip">
            <span>
              <Heart size={13} />
              临时 HP <b>{s.temp_hp}</b>
            </span>
            <span>
              <Footprints size={13} />
              速度 <b>{s.effective_speed} ft</b>
            </span>
            <span>
              <Gauge size={13} />
              疲乏 <b>{s.exhaustion} / 6</b>
            </span>
            <span>
              <Dices size={13} />
              生命骰{" "}
              <b>
                {s.hit_dice}d{s.hit_die}
              </b>
            </span>
          </div>
          <div className="skill-grid">
            {Object.entries(data?.skills || {}).map(
              ([id, v]: [string, any]) => (
                <span
                  key={id}
                  className={s.skills.includes(id) ? "proficient" : ""}
                >
                  {s.skills.includes(id) ? "◆" : "◇"} {v.name}
                  <b>
                    {mods(v.ability) +
                      (s.skills.includes(id)
                        ? s.proficiency * (s.expertise.includes(id) ? 2 : 1)
                        : 0)}
                  </b>
                </span>
              ),
            )}
          </div>
          </>}
          {hostControls && room.is_host && (
            <div className="rule-form">
              <h3>
                <Dices size={15} />
                发起检定请求
              </h3>
              <div className="rule-form-row">
                <Select label="技能 / 豁免" value={skill} onChange={setSkill}>
                  {Object.entries(data?.skills || {}).map(
                    ([k, v]: [string, any]) => (
                      <option key={k} value={k}>
                        {v.name}
                      </option>
                    ),
                  )}
                  {Object.entries(data?.abilities || {}).map(([k, v]) => (
                    <option key={"save-" + k} value={"save-" + k}>
                      {String(v)}豁免
                    </option>
                  ))}
                </Select>
                <label>
                  DC
                  <input
                    type="number"
                    min={0}
                    max={40}
                    value={dc}
                    onChange={(e) => setDc(+e.target.value)}
                  />
                </label>
                <Select label="掷骰方式" value={adv} onChange={setAdv}>
                  <option value="normal">正常</option>
                  <option value="advantage">优势</option>
                  <option value="disadvantage">劣势</option>
                </Select>
              </div>
              <button
                className="primary"
                disabled={blocked}
                onClick={() =>
                  run({
                    op: "request_check",
                    kind: skill.startsWith("save-") ? "save" : "check",
                    skill: skill.startsWith("save-") ? undefined : skill,
                    ability: skill.replace("save-", ""),
                    dc,
                    advantage: adv === "advantage",
                    disadvantage: adv === "disadvantage",
                  })
                }
              >
                <Dices size={15} />
                请求掷骰
              </button>
            </div>
          )}
          {!hostControls && <>
          <div className="death-track">
            <span>濒死豁免</span>
            <b className="death-success">
              {"●".repeat(s.death.successes)}
              {"○".repeat(Math.max(0, 3 - s.death.successes))}
            </b>
            <b className="death-failure">
              {"●".repeat(Math.min(3, s.death.failures))}
              {"○".repeat(Math.max(0, 3 - s.death.failures))}
            </b>
            <strong>
              {s.death.dead
                ? "已死亡"
                : s.death.stable
                  ? "已稳定"
                  : c.hp === 0
                    ? "濒死"
                    : "状态正常"}
            </strong>
            {canPlay && c.hp === 0 && !s.death.dead && !s.death.stable && (
              <button
                className="secondary"
                disabled={blocked}
                onClick={() => run({ op: "death_save" })}
              >
                进行豁免
              </button>
            )}
          </div>
          </>}
          {hostControls && room.is_host && (
            <div className="rule-form">
              <h3>
                <Heart size={15} />
                主持裁定与休息
              </h3>
              <div className="rule-form-row">
                <label>
                  数值
                  <input
                    type="number"
                    value={amount}
                    min={0}
                    onChange={(e) => setAmount(+e.target.value)}
                  />
                </label>
                <button
                  className="secondary"
                  disabled={blocked}
                  onClick={() => run({ op: "damage", amount })}
                >
                  应用伤害
                </button>
                <button
                  className="secondary"
                  disabled={blocked}
                  onClick={() => run({ op: "heal", amount })}
                >
                  恢复 HP
                </button>
              </div>
              <div className="rule-form-row">
                <Select label="状态" value={condition} onChange={setCondition}>
                  {Object.entries(data?.conditions || {}).map(([k, v]) => (
                    <option key={k} value={k}>
                      {String(v)}
                    </option>
                  ))}
                </Select>
                <button
                  className="secondary"
                  disabled={blocked}
                  onClick={() => run({ op: "condition", condition })}
                >
                  添加
                </button>
                <button
                  className="secondary"
                  disabled={blocked}
                  onClick={() =>
                    run({ op: "condition", condition, remove: true })
                  }
                >
                  解除
                </button>
              </div>
              {!room.table_rest && (
              <div className="rule-form-row">
                <label>
                  消耗生命骰
                  <input
                    type="number"
                    value={hpDice}
                    min={0}
                    max={s.hit_dice}
                    onChange={(e) => setHpDice(+e.target.value)}
                  />
                </label>
                <button
                  className="secondary"
                  disabled={blocked}
                  onClick={() =>
                    run({ op: "rest", kind: "short", hit_dice: hpDice })
                  }
                >
                  短休 · 1小时
                </button>
                <button
                  className="secondary"
                  disabled={blocked}
                  onClick={() => run({ op: "rest", kind: "long" })}
                >
                  长休 · 8小时
                </button>
              </div>
              )}
              <div className="rule-form-row">
                <button
                  className="text-button"
                  disabled={blocked}
                  onClick={() =>
                    run({
                      op: "exhaustion",
                      level: Math.min(6, s.exhaustion + 1),
                    })
                  }
                >
                  疲乏 +1
                </button>
                <button
                  className="text-button"
                  disabled={blocked}
                  onClick={() =>
                    run({
                      op: "exhaustion",
                      level: Math.max(0, s.exhaustion - 1),
                    })
                  }
                >
                  疲乏 −1
                </button>
                <button
                  className="text-button"
                  disabled={blocked}
                  onClick={() => run({ op: "inspiration" })}
                >
                  授予英雄激励
                </button>
                <button
                  className="text-button"
                  disabled={blocked}
                  onClick={() => cmd.run({ op: "wait", hours: 16 })}
                >
                  世界经过16小时
                </button>
              </div>
            </div>
          )}
        </>
      )}
      {tab === "gear" && <InventoryPanel room={room} characterId={c.id} onChange={onChange}/>}
      {tab === "magic" && (
        <>
          <div className="spell-summary">
            <span>
              法术豁免 DC <b>{s.spell_dc || "—"}</b>
            </span>
            <span>
              法术攻击{" "}
              <b>{s.spell_attack != null ? "+" + s.spell_attack : "—"}</b>
            </span>
            <span>
              专注 <b>{s.concentration?.spell ? (data?.spells.find((sp: any) => sp.id === s.concentration.spell.replace(/^spell:/, ""))?.name_zh || "专注中") : "无"}</b>
            </span>
          </div>
          <SlotTrack
            slots={Object.fromEntries(Object.entries(s.slots || {}).map(([rank, v]: [string, any]) => [rank, { max: v.max, remaining: v.remaining }]))}
            recovery={s.class_id === "warlock" ? "short" : "long"}
          />
          {([
            ["已习得戏法", c.rules_content?.spell_record?.cantrips],
            [s.class_id === "wizard" ? "法术书" : "已习得环阶法术", c.rules_content?.spell_record?.learned],
            ["当前准备法术", c.rules_content?.spell_record?.prepared ?? s.prepared],
            ["特性授予法术", c.rules_content?.spell_record?.always],
          ] as [string, string[] | undefined][]).map(([label, ids]) =>
            ids?.length || label === "当前准备法术" ? (
              <section key={label} aria-label={label}>
                <h4>{label}</h4>
                {ids?.length ? <div className="prepared-list">
                  {ids.map(id => {
                    const spell = data?.spells.find((entry: any) => entry.id === id);
                    return <div key={id}>
                      <ScrollText size={14} />
                      <span>{spell?.name_zh || spell?.name || "法术名称不可用"}</span>
                      {spell && <small>{spell.level ? spell.level + "环" : "戏法"}</small>}
                    </div>;
                  })}
                </div> : <p className="empty-line">暂无已准备法术。</p>}
              </section>
            ) : null
          )}
          {room.is_host && (!s.detailed_rules || room.battle_lab) && (!room.table_rest || (room.party_setup && !room.party_confirmed)) && s.spellcasting && !(s.class_id === "fighter" && s.subclass === "eldritch-knight") && (
            <>
              <h3>
                <ScrollText size={15} />
                准备法术
              </h3>
              <select
                aria-label="准备法术列表"
                multiple
                size={8}
                value={prepared}
                onChange={(e) =>
                  setPrepared(
                    Array.from(e.target.selectedOptions, (o) => o.value),
                  )
                }
              >
                {data?.spells
                  .filter(
                    (sp: any) =>
                      sp.classes.includes(s.class_id) &&
                      sp.level <=
                        Math.max(0, ...Object.keys(s.slots).map(Number)),
                  )
                  .map((sp: any) => (
                    <option key={sp.id} value={sp.id}>
                      {sp.level ? sp.level + "环" : "戏法"} · {sp.name_zh || sp.name}
                    </option>
                  ))}
              </select>
              <button
                className="secondary"
                disabled={blocked}
                onClick={() => run({ op: "prepare", spells: prepared })}
              >
                保存准备列表
              </button>
            </>
          )}
          {!!c.resource_rows?.length && (
            <h3>
              <Zap size={15} />
              职业资源
            </h3>
          )}
          <ResourceGrid rows={c.resource_rows ?? []} />
          <FeatureActions options={c.feature_options||[]} canAct={canPlay} pending={!!blocked}
            onUse={(feature,parameters)=>run({op:"feature",feature,...parameters,...(room.combat?.active?{turn_id:room.combat.turn_id||`${room.combat.encounter_id}:${room.combat.serial}`}:{})})}/>
          {s.arcane_ward&&<p>奥术守御：{s.arcane_ward.hp}/{s.arcane_ward.max_hp} HP（先于临时HP吸收伤害）</p>}
          <div className="inspiration">
            <Flame size={17} />
            <span>英雄激励：{s.heroic_inspiration ? "可用" : "未持有"}</span>
            {canPlay && s.heroic_inspiration && (
              <button
                className="text-button"
                disabled={blocked}
                onClick={() => run({ op: "inspiration_reroll", sides: 20 })}
              >
                立即重掷 d20
              </button>
            )}
          </div>
        </>
      )}
      {(tab === "growth" || hostControls) && (
        <>
          <div className="rule-stat-strip">
            <span>
              等级 <b>{s.level}</b>
            </span>
            <span>
              经验值 <b>{s.xp} XP</b>
            </span>
            <span>
              生命骰 <b>d{s.hit_die}</b>
            </span>
          </div>
          {hostControls && room.is_host && (
            <div className="rule-form-row">
              <label>
                奖励 XP
                <input
                  type="number"
                  min={0}
                  value={xp}
                  onChange={(e) => setXp(+e.target.value)}
                />
              </label>
              <button
                className="secondary"
                disabled={blocked}
                onClick={() => run({ op: "xp", amount: xp })}
              >
                授予经验
              </button>
            </div>
          )}
          <p className="rule-note">{s.next_level_xp == null ? (s.level >= 20 ? "已达到20级上限" : "经验达到门槛时由服务器自动升级") : `下一级需要累计 ${s.next_level_xp} XP，还差 ${Math.max(0, s.next_level_xp - s.xp)} XP`}</p>
          <PendingLevelUps room={{...room, characters: [c]}} onChange={onChange} />
          {!s.level_confirmation && !s.rule_review && <RuleChoices room={room} character={c} onChange={onChange} />}
          {s.spellcasting && <SpellAcquisition room={room} character={c} onChange={onChange} />}
          {s.pending_choices?.map((note: string, i: number) => (
            <p className="rule-note" key={i}>
              {note}
            </p>
          ))}
          {hostControls && room.is_host && (
            <div className="rule-form">
              <h3>确认职业 / 专长 / 物种裁定</h3>
              <p className="rule-note">
                先核对SRD原文及角色前提，再记录选择。此入口由主持负责判断，不代表特性已自动验证。
              </p>
              <label>
                选择与裁定理由
                <textarea
                  value={ruling}
                  onChange={(e) => setRuling(e.target.value)}
                  placeholder="例如：4级选择属性提升，力量+2。已核对职业表。"
                />
              </label>
              <div className="rule-form-row">
                <label>
                  SRD 来源页
                  <input
                    type="number"
                    min={1}
                    max={364}
                    value={sourcePage}
                    onChange={(e) => setSourcePage(+e.target.value)}
                  />
                </label>
                <Select
                  label="可选属性调整"
                  value={abilityRuling}
                  onChange={setAbilityRuling}
                >
                  <option value="none">只记录选择</option>
                  {Object.entries(data?.abilities || {}).map(([k, v]) => (
                    <option key={k} value={k}>
                      {String(v)} +2
                    </option>
                  ))}
                </Select>
                <button
                  className="secondary"
                  disabled={blocked || ruling.trim().length < 3}
                  onClick={() =>
                    run({
                      op: "apply_ruling",
                      feature: ruling.slice(0, 120),
                      reason: ruling,
                      source_page: sourcePage,
                      abilities:
                        abilityRuling === "none"
                          ? {}
                          : {
                              [abilityRuling]: Math.min(
                                30,
                                s.abilities[abilityRuling] + 2,
                              ),
                            },
                    })
                  }
                >
                  记录并应用裁定
                </button>
              </div>
            </div>
          )}
          {s.rulings?.map((r: any, i: number) => (
            <p className="rule-note" key={i}>
              {r.feature} · SRD p.{r.page}：{r.reason}
            </p>
          ))}
        </>
      )}
      <Feedback state={cmd} />
      {error && <p className="rule-error">{error}</p>}
      <p className="rules-footnote">
        {ATTR}
      </p>
    </section>
  );
}

export function CharacterBuilder({
  c,
  catalog,
  busy,
  onSubmit,
}: {
  c: C;
  catalog: any;
  busy: boolean;
  onSubmit: (cmd: any) => Promise<any>;
}) {
  const [cls, setCls] = useState(c.dnd.class_id),
    [name, setName] = useState(c.name),
    [persona, setPersona] = useState(c.persona || ""),
    [species, setSpecies] = useState(c.dnd.species),
    [bg, setBg] = useState(c.dnd.background),
    [scores, setScores] = useState<Record<string, number>>(Object.fromEntries(Object.keys(catalog.abilities).map((key) => [key, 0]))),
    [plus2, setPlus2] = useState(catalog.backgrounds[bg].abilities[0]),
    [plus1, setPlus1] = useState(catalog.backgrounds[bg].abilities[1]),
    [skills, setSkills] = useState<string[]>([]),
    [method, setMethod] = useState("standard"),
    [rolled, setRolled] = useState<number[]>(c.dnd.rolled_scores || []);
  useEffect(() => {
    const allowed = catalog.backgrounds[bg].abilities;
    setPlus2(allowed[0]);
    setPlus1(allowed[1]);
    setSkills([]);
  }, [bg, cls]);
  const costs: Record<number, number> = { 8: 0, 9: 1, 10: 2, 11: 3, 12: 4, 13: 5, 14: 7, 15: 9 };
  const remaining = 27 - Object.values(scores).reduce((total, score) => total + (costs[score] || 0), 0);
  const pool = method === "rolled" ? rolled : [15, 14, 13, 12, 10, 8];
  function changeMethod(value: string) {
    setMethod(value);
    setScores(Object.fromEntries(Object.keys(catalog.abilities).map((key) => [key, value === "point-buy" ? 8 : 0])));
  }
  function available(key: string, value: number) {
    const used = Object.entries(scores).filter(([ability, score]) => ability !== key && score === value).length;
    return pool.filter((score) => score === value).length > used;
  }
  return (
    <form
      className="rule-form"
      onSubmit={(e) => {
        e.preventDefault();
        void onSubmit({
          op: "configure",
          name,
          persona,
          score_method: method,
          class_id: cls,
          species,
          background: bg,
          scores,
          boosts: { [plus2]: 2, [plus1]: 1 },
          skills: skills.length ? skills : undefined,
        });
      }}
    >
      <h3>完成初始角色创建</h3>
      <div className="rule-form-row">
        <label>角色姓名<input required maxLength={50} value={name} onChange={(event) => setName(event.target.value)} /></label>
        <label>性格与扮演<input maxLength={6000} value={persona} onChange={(event) => setPersona(event.target.value)} /></label>
      </div>
      <p className="rule-note">
        仅可完成一次。属性来源与背景加值由服务器校验，完成后按职业和起始等级重算 HP
        和装备。
      </p>
      <Select label="属性生成方式" value={method} onChange={changeMethod}>
        <option value="standard">标准数组</option>
        <option value="point-buy">27点购点</option>
        <option value="rolled">掷骰：4d6取最高3颗</option>
      </Select>
      {method === "rolled" && (
        <>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={async () => {
              const result = await onSubmit({ op: "roll_abilities" });
              if (result?.values) {
                setRolled(result.values);
                setScores(Object.fromEntries(Object.keys(catalog.abilities).map((key) => [key, 0])));
              }
            }}
          >
            {rolled.length ? "重新掷骰" : "生成6组属性"}
          </button>
          <p className="rule-note">
            {rolled.length
              ? rolled.join(" / ")
              : "建卡确认前可重复掷骰；使用服务器保存的最新6个值进行分配。"}
          </p>
        </>
      )}
      <div className="rule-form-row">
        <Select label="职业" value={cls} onChange={setCls}>
          {Object.values(catalog.classes).map((v: any) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </Select>
        <Select label="物种" value={species} onChange={setSpecies}>
          {Object.entries(catalog.species).map(([k, v]) => (
            <option key={k} value={k}>
              {String(v)}
            </option>
          ))}
        </Select>
        <Select label="背景" value={bg} onChange={setBg}>
          {Object.entries(catalog.backgrounds).map(([k, v]: [string, any]) => (
            <option key={k} value={k}>
              {v.name}
            </option>
          ))}
        </Select>
      </div>
      {method === "point-buy" && <p role="status">剩余点数：{remaining} / 27</p>}
      <div className="ability-inputs">
        {Object.entries(catalog.abilities).map(([key, label]) => (
          <label key={key}>
            {String(label)}
            {method === "point-buy" ? <span>
              <button type="button" aria-label={`${label}减点`} disabled={busy || scores[key] <= 8} onClick={() => setScores({ ...scores, [key]: scores[key] - 1 })}>−</button>
              <output aria-label={`${label}数值`}>{scores[key]}</output>
              <button type="button" aria-label={`${label}加点`} disabled={busy || scores[key] >= 15 || costs[scores[key] + 1] - costs[scores[key]] > remaining} onClick={() => setScores({ ...scores, [key]: scores[key] + 1 })}>+</button>
            </span> : <select aria-label={`${label}属性分配`} disabled={busy} value={scores[key]} onChange={(event) => setScores({ ...scores, [key]: +event.target.value })}>
              <option value={0}>未分配</option>
              {Array.from(new Set(pool)).filter((value) => available(key, value)).map((value) => <option key={value} value={value}>{value}</option>)}
            </select>}
          </label>
        ))}
      </div>
      <div className="rule-form-row">
        <Select label="背景 +2" value={plus2} onChange={setPlus2}>
          {catalog.backgrounds[bg].abilities.map((k: string) => (
            <option key={k} value={k}>
              {catalog.abilities[k]}
            </option>
          ))}
        </Select>
        <Select label="背景 +1" value={plus1} onChange={setPlus1}>
          {catalog.backgrounds[bg].abilities.map((k: string) => (
            <option key={k} value={k}>
              {catalog.abilities[k]}
            </option>
          ))}
        </Select>
      </div>
      <fieldset>
        <legend>职业技能（选 {catalog.classes[cls].skill_count} 项，已选 {skills.length} 项）</legend>
        <p className="rule-note">再次点击可取消；超过上限时替换最早选中的技能。</p>
        {catalog.classes[cls].skills.map((skill: string) => <button key={skill} type="button" className={skills.includes(skill) ? "primary" : "secondary"} aria-pressed={skills.includes(skill)} disabled={busy} onClick={() => setSkills((previous) => previous.includes(skill) ? previous.filter((value) => value !== skill) : [...previous, skill].slice(-catalog.classes[cls].skill_count))}>{catalog.skills[skill].name}</button>)}
      </fieldset>
      <p className="rule-note">背景技能：{catalog.backgrounds[bg].skills?.map((skill: string) => catalog.skills[skill]?.name || skill).join("、")}；起源专长：{catalog.backgrounds[bg].feat_name || "查看背景详情"}。专长具体效果及背景工具、装备选择仍需主持核对。</p>
      <button
        className="primary"
        disabled={
          busy || plus2 === plus1 || Object.values(scores).some((score) => score === 0) || (method === "point-buy" && remaining < 0) || skills.length !== catalog.classes[cls].skill_count || (method === "rolled" && !rolled.length)
        }
      >
        保存基础角色卡
      </button>
    </form>
  );
}

export function CharacterCreation({ room, character, onChange }: Props & { character: C }) {
  const { data, error } = useCatalog();
  const cmd = useCommand(room, onChange);
  const canEdit = (character.can_control && character.mode === "human") || character.can_manage_ai;
  if (character.dnd?.creation_training) {
    return <section>
      <Hint>完成 {character.dnd.level} 级所需的职业、背景和法术选择后，确认角色卡。</Hint>
      <RuleChoices room={room} character={character} onChange={onChange} />
      {(character.can_confirm_level || canEdit) && <button className="primary"
        disabled={cmd.busy || room.busy || room.paused || !!character.rules_content?.requirements?.length}
        onClick={() => cmd.run({ op: "finish_character_creation", actor_id: character.id })}>
        确认 {character.dnd.level} 级角色卡
      </button>}
      <Feedback state={cmd} />
    </section>;
  }
  return <section>
    <Hint>这位队友尚未完成建卡。请选择职业、物种、背景、属性和技能；完成后将按职业生成起始装备。</Hint>
    {canEdit && data ? <>
      <CharacterBuilder key={character.id} c={character} catalog={data} busy={cmd.busy || room.busy || room.paused} onSubmit={(command) => cmd.run({ ...command, actor_id: character.id })} />
      <button className="secondary" disabled={cmd.busy || room.busy || room.paused} onClick={() => cmd.run({ op: "configure", actor_id: character.id })}>快速建卡 · 使用推荐配置</button>
    </> : <Hint>等待该角色的控制者完成创建。</Hint>}
    {error && <p role="alert">{error}</p>}
    <Feedback state={cmd} />
  </section>;
}

export function PartyPreparation({ room, onChange }: Props) {
  const cmd = useCommand(room, onChange);
  const [selected, setSelected] = useState("");
  const pending = (room.characters as C[]).filter((character) =>
    !character.dnd?.configured || character.dnd.creation_training
  );
  const character = pending.find((character) => character.id === selected) || pending.find((character) => character.can_control || character.can_manage_ai) || pending[0];
  return <section className="rule-form">
    <h3>开场准备 · 创建角色与确认队伍</h3>
    <Hint>队伍从 {room.starting_level ?? 1} 级开始。完成所有角色的职业与法术选择后，由房主确认队伍。</Hint>
    {pending.length ? <>
      <Select label="待创建角色" value={character?.id || ""} onChange={setSelected}>
        {pending.map((character) => <option key={character.id} value={character.id}>{character.name} · {character.mode === "ai" ? "AI队友" : "玩家角色"}</option>)}
      </Select>
      {character && <CharacterCreation key={character.id} room={room} character={character} onChange={onChange} />}
    </> : <>
      <p>角色已全部创建，请核对队伍后确认。</p>
      {room.characters.map((character: C) => <p key={character.id}>{character.name} · {character.role} · HP {character.hp} · AC {character.ac}</p>)}
      {room.is_host ? <button className="primary" disabled={cmd.busy || room.busy} onClick={() => cmd.run({ op: "confirm_party" })}>确认队伍，准备开场</button> : <Hint>等待房主确认队伍。</Hint>}
    </>}
    <Feedback state={cmd} />
  </section>;
}

export function PendingLevelUps({ room, onChange }: Props) {
  const cmd = useCommand(room, onChange);
  const characters = (room.characters as C[]).filter(c => c.dnd?.level_confirmation || c.dnd?.rule_review);
  if (!characters.length) return null;
  return <section className="level-up-notice" aria-label="待确认升级" role="region">
    <h3><TrendingUp size={18} /> 升级待确认</h3>
    <p>请核对升级或详细规则选择，所有角色确认后才能继续剧情。</p>
    {characters.map(c => {
      const change = c.dnd.level_confirmation || {id:c.dnd.rule_review,from_level:c.dnd.level,to_level:c.dnd.level,changes:[{hp_gain:0,proficiency_before:c.dnd.proficiency,proficiency_after:c.dnd.proficiency,slots_before:c.dnd.slots,slots_after:c.dnd.slots}],notice:"补全当前等级的规则选择，不改变经验和等级。"};
      const reviewOnly=!c.dnd.level_confirmation;
      const first = change.changes[0], last = change.changes[change.changes.length-1];
      return <article key={c.id}>
        <h4>{c.name} · Lv.{change.from_level} → Lv.{change.to_level}</h4>
        {!reviewOnly && <><p>累计 {c.dnd.xp} XP · 最大生命值 +{change.changes.reduce((n: number, v: any) => n + v.hp_gain, 0)}（现为 {c.max_hp}） · 生命骰 +{change.changes.length}</p>
        <p>熟练加值 +{first.proficiency_before} → +{last.proficiency_after}</p>
        <p>法术位上限：{Object.keys(last.slots_after).length ? Object.entries(last.slots_after).map(([lv, slot]: any) => `${lv}环 ${first.slots_before[lv]?.max || 0} → ${slot.max}`).join('；') : '无'}</p></>}
        <p className="rule-note">{change.notice}</p>
        <RuleChoices room={room} character={c} onChange={onChange} />
        {c.can_confirm_level ? <button className="primary" disabled={cmd.busy || room.busy || room.paused || !!room.combat?.active || !!c.rules_content?.requirements?.length} onClick={() => cmd.run({op: 'confirm_level_up', actor_id: c.id, confirmation_id: change.id})}>确认 {c.name} 的基础成长</button> : <p className="rule-note">等待该角色绑定账号确认{!c.owner ? '（无主 AI 队友由主持者确认）' : ''}。</p>}
      </article>;
    })}
    <Feedback state={cmd} />
  </section>;
}

export type PendingCheck = { power_id?: string; power_name?: string; automatic?: boolean; id: string; actor_id: string; label: string };

export function PendingChecks({ room, onChange, checks = room.pending_checks, event }: Props & {
  checks?: PendingCheck[];
  event?: { seq: number; text: string };
}) {
  const cmd = useCommand(room, onChange);
  if (!checks?.length) return null;
  const choice = room.rule_windows?.[0];
  const waitingForChoice = !!choice;
  return <section className="rule-form" id={event ? "event-" + event.seq : undefined}>
    <h3>DM 请求的检定</h3>
    {event && <p>{event.text}</p>}
    {checks.map((check) => {
      const character = [...room.characters, ...(room.combat?.enemies || [])].find((character: C) => character.id === check.actor_id);
      const canRoll = character && ((character.can_control && character.mode === "human") || character.can_manage_ai || (room.is_host && !character.owner));
      return <div className="rule-form-row" key={check.id}>
        {!event && <span>{[character?.name || "角色",check.power_name,check.label].filter(Boolean).join(" · ")}</span>}
        {waitingForChoice ? <span>{choice.check_id === check.id && choice.can_answer ? "请在上方完成规则选择" : "等待规则选择"}</span> : check.automatic && character?.mode === "ai" ? <span>AI 正在掷骰</span> : canRoll ? <button className="primary" disabled={cmd.busy || room.busy || room.paused} onClick={() => cmd.run({ op: "resolve_check", check_id: check.id })}>确认掷骰</button> : <span>等待角色掷骰</span>}
        {room.is_host && !check.power_id && <button className="secondary" disabled={cmd.busy || room.busy || waitingForChoice} onClick={() => cmd.run({ op: "cancel_check", check_id: check.id })}>取消请求</button>}
      </div>;
    })}
    <Feedback state={cmd} />
  </section>;
}

export function DndHost({ room, onChange }: Props) {
  const [selected, setSelected] = useState(room.characters[0]?.id || "");
  if (!room.is_host) return null;
  const characters = [...room.characters, ...(room.combat?.enemies || [])];
  const character = characters.find((character: C) => character.id === selected) || characters[0];
  return <>
    <ModalTitle icon={<Shield size={19} />} title="主持操作" />
    <Select label="操作对象" value={character?.id || ""} onChange={setSelected}>
      {characters.map((character: C) => <option key={character.id} value={character.id}>{character.name}</option>)}
    </Select>
    {character && <DndSheet key={character.id} character={character} room={room} onChange={onChange} hostControls />}
    <PendingChecks room={room} onChange={onChange} />
  </>;
}

export function DndCombat({ room, onChange }: Props) {
  const cmd = useCommand(room, onChange);
  const { data } = useCatalog();
  const combat = room.combat;
  const everyone: C[] = [...room.characters, ...(combat?.enemies || [])];
  const current: C | undefined = combat?.active
    ? everyone.find((c) => c.id === combat.order[combat.index])
    : undefined;
  const [actorId, setActorId] = useState(
      current?.id ||
        room.characters.find((c: C) => c.can_control)?.id ||
        room.characters[0]?.id ||
        "",
    ),
    [target, setTarget] = useState(""),
    [castTargets, setCastTargets] = useState<string[]>([]),
    [weapon, setWeapon] = useState(""),
    [spell, setSpell] = useState(""),
    [slot, setSlot] = useState(0),
    [distance, setDistance] = useState(5),
    [adv, setAdv] = useState("normal"),
    [cover, setCover] = useState(0),
    [mastery, setMastery] = useState(false),
    [mode, setMode] = useState("attack");
  const [enemies, setEnemies] = useState([
    {
      name: "敌方守卫",
      hp: 11,
      ac: 16,
      dex: 12,
      attack_bonus: 3,
      damage: "1d6+1",
    },
  ]);
  useEffect(() => {
    if (current) setActorId(current.id);
  }, [current?.id]);
  const c = everyone.find((c) => c.id === actorId);
  const s = c?.dnd;
  const canAct =
    !!c &&
    ((c.can_control && c.mode === "human") ||
      (room.is_host && c.owner === null));
  useEffect(() => {
    setWeapon(s?.weapons[0] || "longsword");
    setSpell(s?.prepared[0] || "");
    setSlot(0);
  }, [actorId]);
  useEffect(() => {
    const enemyActor = (combat?.enemies || []).some((x: C) => x.id === actorId);
    const choice =
      (enemyActor ? room.characters : combat?.enemies || []).find(
        (x: C) => x.hp > 0,
      ) || everyone.find((x) => x.id !== actorId);
    setTarget(choice?.id || "");
    setCastTargets(choice ? [choice.id] : []);
  }, [actorId, combat?.active]);
  useEffect(() => {
    const sp = data?.spells.find((x: any) => x.id === spell);
    setSlot(sp?.level || 0);
  }, [spell, data]);
  const blocked = cmd.busy || room.busy || room.paused;
  return (
    <>
      <ModalTitle icon={<Swords size={19} />} title="战斗">
        {combat?.active ? (
          <Chip tone="danger" icon={<span className="dot" />}>
            进行中 · 第 {combat.round} 轮
          </Chip>
        ) : (
          <Chip>未开始</Chip>
        )}
      </ModalTitle>
      {!combat?.active ? (
        <>
          {room.is_host ? (
            <>
              <div className="encounter-roster">
                {enemies.map((enemy, i) => (
                  <div className="enemy-editor" key={i}>
                    <label>
                      敌人名称
                      <input
                        value={enemy.name}
                        onChange={(e) =>
                          setEnemies(
                            enemies.map((x, j) =>
                              j === i ? { ...x, name: e.target.value } : x,
                            ),
                          )
                        }
                      />
                    </label>
                    {(["hp", "ac", "dex", "attack_bonus"] as const).map((k) => (
                      <label key={k}>
                        {
                          {
                            hp: "HP",
                            ac: "AC",
                            dex: "敏捷",
                            attack_bonus: "攻击加值",
                          }[k]
                        }
                        <input
                          type="number"
                          value={enemy[k]}
                          onChange={(e) =>
                            setEnemies(
                              enemies.map((x, j) =>
                                j === i ? { ...x, [k]: +e.target.value } : x,
                              ),
                            )
                          }
                        />
                      </label>
                    ))}
                    <label>
                      伤害骰
                      <input
                        value={enemy.damage}
                        onChange={(e) =>
                          setEnemies(
                            enemies.map((x, j) =>
                              j === i ? { ...x, damage: e.target.value } : x,
                            ),
                          )
                        }
                      />
                    </label>
                    <button
                      type="button"
                      className="text-button"
                      onClick={() =>
                        setEnemies(enemies.filter((_, j) => i !== j))
                      }
                    >
                      移除
                    </button>
                  </div>
                ))}
              </div>
              <div className="rule-form-row">
                <button
                  className="secondary"
                  disabled={enemies.length >= 12}
                  onClick={() =>
                    setEnemies([
                      ...enemies,
                      {
                        name: "敌人 " + (enemies.length + 1),
                        hp: 10,
                        ac: 12,
                        dex: 10,
                        attack_bonus: 3,
                        damage: "1d6+1",
                      },
                    ])
                  }
                >
                  <Plus size={14} />
                  添加敌人
                </button>
                <button
                  className="primary"
                  disabled={blocked || !enemies.length}
                  onClick={() => cmd.run({ op: "start_combat", enemies })}
                >
                  <Dices size={15} />
                  掷先攻并开始战斗
                </button>
              </div>
              <Hint>
                距离、视线、反应触发与范围覆盖由主持者确认；怪物完整数据见规则书“怪物”章节。
              </Hint>
            </>
          ) : (
            <div className="feed-empty">
              <Swords size={20} />
              <span>等待主持者开始战斗</span>
            </div>
          )}
        </>
      ) : (
        <>
          <div className="combat-turn-banner">
            <div>
              <Flame size={21} />
              <span>
                第 {combat.round} 轮<strong>{current?.name} 的回合</strong>
              </span>
            </div>
            {room.is_host && current?.mode === "ai" && (
              <button
                className="secondary"
                disabled={blocked}
                onClick={async () => {
                  try {
                    await request("/rooms/" + room.id + "/dnd/ai-turn", {});
                    await onChange();
                  } catch (e) {
                    window.alert((e as Error).message);
                  }
                }}
              >
                <Flame size={14} />让 AI 行动
              </button>
            )}
            {room.is_host && (
              <button
                className="primary"
                disabled={blocked}
                onClick={() => cmd.run({ op: "next_turn" })}
              >
                下一回合 <ChevronRight size={15} />
              </button>
            )}
          </div>
          <div className="initiative-track">
            {combat.order.map((id: string, i: number) => {
              const c = everyone.find((c) => c.id === id);
              return (
                <button
                  key={id}
                  className={
                    (current?.id === id ? "active " : "") +
                    (actorId === id ? "selected" : "")
                  }
                  onClick={() => setActorId(id)}
                >
                  <span>{i + 1}</span>
                  <strong>{c?.name}</strong>
                  <small>
                    HP {c?.hp}/{c?.max_hp}
                  </small>
                  {current?.id === id && <Flame size={12} />}
                </button>
              );
            })}
          </div>
          {c && (
            <>
              <div className="combat-resources">
                <span>
                  动作 <b>{combat.budgets[c.id]?.action}</b>
                </span>
                <span>
                  附赠 <b>{combat.budgets[c.id]?.bonus}</b>
                </span>
                <span>
                  反应 <b>{combat.budgets[c.id]?.reaction}</b>
                </span>
                <span>
                  额外攻击 <b>{combat.budgets[c.id]?.attacks}</b>
                </span>
                <span>
                  移动 <b>{combat.budgets[c.id]?.movement} ft</b>
                </span>
              </div>
              {!canAct && (
                <Hint>
                  这是其他玩家绑定的角色，只有所属玩家可以操作；AI 行动由 DM
                  工具执行。
                </Hint>
              )}
              <nav className="rule-tabs">
                {(
                  [
                    ["attack", "武器攻击", Swords],
                    ["cast", "施放法术", WandSparkles],
                    ["action", "通用动作", Footprints],
                  ] as const
                ).map(([k, v, Icon]) => (
                  <button
                    key={k}
                    className={mode === k ? "active" : ""}
                    onClick={() => setMode(k)}
                  >
                    <Icon size={14} />
                    {v}
                  </button>
                ))}
              </nav>
              {mode !== "action" && (
                <>
                  <div className="rule-form-row">
                    {mode === "cast" ? (
                      <label>
                        法术目标（可多选）
                        <select
                          multiple
                          size={Math.min(4, everyone.length)}
                          value={castTargets}
                          onChange={(e) =>
                            setCastTargets(
                              Array.from(
                                e.target.selectedOptions,
                                (o) => o.value,
                              ),
                            )
                          }
                        >
                          {everyone.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name} · HP {c.hp}
                            </option>
                          ))}
                        </select>
                      </label>
                    ) : (
                      <Select label="目标" value={target} onChange={setTarget}>
                        {everyone
                          .filter((x) => x.id !== actorId)
                          .map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name} · HP {c.hp}
                            </option>
                          ))}
                      </Select>
                    )}
                    <label>
                      距离（英尺）
                      <input
                        type="number"
                        min={0}
                        value={distance}
                        onChange={(e) => setDistance(+e.target.value)}
                      />
                    </label>
                  </div>
                  {mode === "attack" ? (
                    <>
                      <div className="rule-form-row">
                        <Select
                          label="武器"
                          value={weapon}
                          onChange={setWeapon}
                        >
                          {(s?.weapons || []).map((id: string) => (
                            <option key={id} value={id}>
                              {data?.weapons[id]?.name_zh || data?.weapons[id]?.name || data?.spells.find((sp: any) => sp.id === id)?.name_zh || "武器名称不可用"}
                            </option>
                          ))}
                        </Select>
                        <Select
                          label="优势 / 劣势"
                          value={adv}
                          onChange={setAdv}
                        >
                          <option value="normal">正常</option>
                          <option value="advantage">优势</option>
                          <option value="disadvantage">劣势</option>
                        </Select>
                        <Select
                          label="目标掩护"
                          value={String(cover)}
                          onChange={(v) => setCover(+v)}
                        >
                          <option value="0">无遮蔽</option>
                          <option value="2">半掩护 +2</option>
                          <option value="5">四分之三掩护 +5</option>
                        </Select>
                      </div>
                      <label className="rule-checkbox">
                        <input
                          type="checkbox"
                          checked={mastery}
                          onChange={(e) => setMastery(e.target.checked)}
                        />
                        使用已掌握的武器精通
                      </label>
                      <button
                        className="primary"
                        disabled={blocked || !canAct || !target}
                        onClick={() =>
                          cmd.run({
                            op: "attack",
                            actor_id: actorId,
                            target_id: target,
                            weapon,
                            distance,
                            cover,
                            mastery,
                            advantage: adv === "advantage",
                            disadvantage: adv === "disadvantage",
                          })
                        }
                      >
                        <Swords size={15} />
                        攻击并结算伤害
                      </button>
                    </>
                  ) : (
                    <>
                      <div className="rule-form-row">
                        <Select
                          label="已准备法术"
                          value={spell}
                          onChange={setSpell}
                        >
                          {s?.prepared.map((id: string) => {
                            const entry = data?.spells.find((sp: any) => sp.id === id);
                            return <option key={id} value={id}>
                              {entry?.name_zh || entry?.name || "法术名称不可用"}
                            </option>;
                          })}
                        </Select>
                        <Select
                          label="消耗法术位"
                          value={String(slot)}
                          onChange={(v) => setSlot(+v)}
                        >
                          <option value="0">戏法（不消耗）</option>
                          {Object.entries(s?.slots || {}).map(
                            ([k, v]: [string, any]) => (
                              <option value={k} key={k}>
                                {k} 环 · 剩余 {v.remaining}/{v.max}
                              </option>
                            ),
                          )}
                        </Select>
                      </div>
                      <button
                        className="primary"
                        disabled={
                          blocked || !canAct || !spell || !castTargets.length
                        }
                        onClick={() =>
                          cmd.run({
                            op: "cast",
                            actor_id: actorId,
                            spell,
                            slot_level: slot,
                            targets: castTargets,
                            distance,
                          })
                        }
                      >
                        <Flame size={15} />
                        施放法术
                      </button>
                      <p className="rule-note">
                        常用伤害与治疗法术自动结算。其他法术会记录资源并给出原文，等待主持者处理特殊效果；反应法术需先确认触发窗口。
                      </p>
                    </>
                  )}
                </>
              )}
              {mode === "action" && (
                <div className="basic-actions">
                  <CommonActions options={c?.common_actions || []} disabled={blocked||!canAct} onUse={(action,values)=>cmd.run({op:"action",actor_id:actorId,action,...values})}/>
                  <button disabled={blocked||!canAct||!c?.conditions?.includes("prone")} onClick={()=>cmd.run({op:"action",actor_id:actorId,action:"stand"})}>起立</button>
                </div>
              )}
            </>
          )}
          {room.is_host && (
            <button
              className="text-button end-combat"
              disabled={blocked}
              onClick={() => cmd.run({ op: "end_combat" })}
            >
              结束本次遭遇，返回自由探索
            </button>
          )}
        </>
      )}
      <Feedback state={cmd} />
    </>
  );
}
