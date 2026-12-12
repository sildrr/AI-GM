import {companionImage, investigatorImage} from "./coc-portraits";
import {useState, type FormEvent} from "react";
import {requestId} from "./request-id";

type OccupationPreset = {
  id: string; name: string; attributes: Record<string, number>; skills: Record<string, number>;
  luck: number; persona: string;
};
export type CocCatalog = {
  attributes: Record<string, string>; skills: Record<string, [string, number]>; occupations: OccupationPreset[];
};
const EMPTY_CATALOG: CocCatalog = {attributes:{}, skills:{}, occupations:[]};

type Send = (suffix: string, body: object, method?: string) => Promise<boolean>;
export type Investigator = {
  configured: boolean; occupation?: string; attributes?: Record<string, number>; skills?: Record<string, number>;
  san?: number; luck?: number; magic_points?: number; move?: number; marked?: string[];
  major_wound?: boolean; dying?: boolean; dead?: boolean;
  madness?: { status: string; kind: string; text: string; hours?: number };
};
type InvestigatorRow = {companion_id?: string; id: string; name: string; coc?: Investigator; hp: number; max_hp: number; can_control: boolean; can_manage_ai?: boolean; persona?: string};
export type CocPending = {can_answer: false} | {
  can_answer: true; id: string; actor_id: string; control_version: number;
  stage: "roll" | "push" | "review"; reason: string; push_consequence: string;
};
export type CocConflict = {kind: "combat" | "chase"; description: string; order: string[]; turn: number};

export function CocInvestigator({actor, catalog = EMPTY_CATALOG, disabled, send}: {
  actor: InvestigatorRow; catalog?: CocCatalog; disabled: boolean; send: Send;
}) {
  const sheet = actor.coc;
  const starter = catalog.occupations.find(row => row.id === "journalist");
  const [portraitStyle, setPortraitStyle] = useState<"male" | "female">("male");
  const [presetId, setPresetId] = useState(starter?.id ?? "");
  const [occupation, setOccupation] = useState(starter?.name ?? "调查员");
  const [attributes, setAttributes] = useState(starter?.attributes ?? sheet?.attributes ?? {});
  const [skills, setSkills] = useState<Record<string, number>>(starter?.skills ?? {});
  const [luck, setLuck] = useState(starter?.luck ?? 50);
  const [persona, setPersona] = useState(actor.persona ?? "");
  if (!sheet) return null;
  if (!actor.can_control && !actor.can_manage_ai) return <p>{sheet.configured ? "调查员卡已确认。" : "等待角色控制者建卡。"}</p>;
  if (sheet.configured) return <section className="coc-panel">
    <h3>{sheet.occupation} · 调查员卡</h3>
    <p>HP {actor.hp}/{actor.max_hp} · SAN {sheet.san} · 幸运 {sheet.luck} · 魔法值 {sheet.magic_points} · 移动 {sheet.move}</p>
    {(sheet.major_wound || sheet.dying || sheet.dead) && <p>{sheet.dead ? "死亡" : sheet.dying ? "濒死" : "重伤"}</p>}
    {sheet.madness && <p>{sheet.madness.status} {sheet.madness.kind} {sheet.madness.text}</p>}
    <div className="coc-fields">{Object.entries(sheet.attributes || {}).map(([key, value]) =>
      <span key={key}>{catalog.attributes[key] || key} <strong>{value}</strong></span>)}</div>
    <details><summary>技能与成长标记</summary><div className="coc-fields">{Object.entries(sheet.skills || {}).map(([key, value]) =>
      <span key={key}>{catalog.skills[key]?.[0] || key} <strong>{value}%</strong> {sheet.marked?.includes(key) && "· 待成长"}</span>)}</div></details>
  </section>;

  const preset = catalog.occupations.find(row => row.id === presetId);
  const aiPortrait = preset && actor.can_manage_ai && actor.companion_id && companionImage(actor.companion_id, preset.id);
  const base = (key: string, stats = attributes) => key === "dodge" ? Math.floor(stats.dex / 2)
    : key === "own-language" ? stats.edu : catalog.skills[key][1];
  const skillRows = Object.entries(catalog.skills).filter(([key]) => key !== "mythos");
  const points = skillRows.reduce((sum, [key]) => sum + Math.max(0, (skills[key] ?? base(key)) - base(key)), 0);
  const templatePoints = preset && skillRows.reduce((sum, [key]) =>
    sum + Math.max(0, (preset.skills[key] ?? base(key, preset.attributes)) - base(key, preset.attributes)), 0);

  function selectPreset(id: string) {
    setPresetId(id);
    const choice = catalog.occupations.find(row => row.id === id);
    if (!choice) return;
    setOccupation(choice.name);
    setAttributes(choice.attributes);
    setSkills(choice.skills);
    setLuck(choice.luck);
  }
  async function confirm(event: FormEvent) {
    event.preventDefault();
    await send("/coc/investigators/" + actor.id, {occupation: occupation.trim(), portrait_occupation: presetId,
      portrait_style: preset && actor.can_control ? portraitStyle : undefined, attributes, skills, luck, persona}, "PUT");
  }
  return <form className="coc-panel" onSubmit={confirm}>
    <h3>创建调查员</h3>
    <label>职业模板<select value={presetId} onChange={event => selectPreset(event.target.value)}>
      <option value="">自定义</option>
      {catalog.occupations.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
    </select></label>
    {aiPortrait && <img className="coc-companion-preview" src={aiPortrait} alt={actor.name + " · " + preset?.name} />}
    {preset && actor.can_control && <div className="coc-portraits" role="group" aria-label="调查员立绘">
      {(["male", "female"] as const).map(style => <button key={style} type="button"
        aria-pressed={portraitStyle === style} onClick={() => setPortraitStyle(style)}>
        <img src={investigatorImage(preset.id, style)} alt="" />
        {style === "male" ? "男性款" : "女性款"}
      </button>)}
    </div>}
    <label>职业名称<input required maxLength={80} value={occupation} onChange={e => setOccupation(e.target.value)} /></label>
    <div className="coc-fields">
      {Object.entries(catalog.attributes).map(([key, label]) => <label key={key}>{label}
        <input type="number" required min={15} max={90} value={attributes[key]}
          onChange={e => setAttributes({...attributes, [key]: Number(e.target.value)})} />
      </label>)}
      <label>幸运<input type="number" required min={15} max={90} value={luck} onChange={e => setLuck(Number(e.target.value))} /></label>
    </div>
    <details><summary>调整技能百分比</summary>
      <p>高于基础值的分配共 {points} 点{templatePoints !== undefined && ` · 模板参考 ${templatePoints} 点`}</p>
      <div className="coc-fields">
        {[...skillRows].sort(([a], [b]) => Number(!!preset?.skills[b]) - Number(!!preset?.skills[a])).map(([key, [label]]) =>
          <label key={key}>{label}{preset?.skills[key] !== undefined && <small>职业预设</small>}
            <input aria-label={label} type="number" min={0} max={99}
              value={skills[key] ?? base(key)}
              onChange={e => setSkills({...skills, [key]: Number(e.target.value)})} />
          </label>)}
      </div>
    </details>
    <label>性格与扮演<textarea rows={3} maxLength={6000} value={persona}
      placeholder="写下性格、习惯、与案件的关系，或希望 AI 托管时遵守的扮演要点。"
      onChange={event => setPersona(event.target.value)} /></label>
    {preset && <button type="button" className="secondary" onClick={() =>
      setPersona(current => (current.trim() ? current.trimEnd() + "\n" + preset.persona : preset.persona).slice(0, 6000))}>加入职业性格范例</button>}
    <button className="primary" disabled={disabled || !occupation.trim()}>确认调查员卡</button>
  </form>;
}

export function CocCheck({check, disabled, send}: {check?: CocPending; disabled: boolean; send: Send}) {
  const [approach, setApproach] = useState("");
  if (!check) return null;
  if (!check.can_answer) return <section className="coc-panel" role="status">等待调查员完成检定。</section>;
  if (check.stage === "review") return <section className="coc-panel" role="status">等待 KP 审核孤注一掷的新方法。</section>;
  const choose = (choice: "roll" | "accept" | "push") => send("/coc/decision", {
    id: check.id, control_version: check.control_version, request_id: requestId(), choice, approach,
  });
  return <section className="coc-panel" aria-label="CoC 待决检定">
    <h3>{check.stage === "roll" ? "KP 请求检定" : "是否孤注一掷"}</h3>
    <p>{check.reason}</p>
    {check.stage === "roll" ? <button className="primary" disabled={disabled} onClick={() => choose("roll")}>掷百分骰</button> : <>
      <p>再次失败的代价：{check.push_consequence}</p>
      <label>你准备换什么方法？<textarea value={approach} maxLength={1000} onChange={e => setApproach(e.target.value)} /></label>
      <div className="coc-actions">
        <button className="primary" disabled={disabled || !approach.trim()} onClick={() => choose("push")}>孤注一掷</button>
        <button className="secondary" disabled={disabled} onClick={() => choose("accept")}>接受失败</button>
      </div>
    </>}
  </section>;
}

export function CocKeeper({choices, investigators, disabled, send}: {
  choices: {id: string; name: string; status: string}[];
  investigators: {id: string; name: string}[];
  disabled: boolean;
  send: Send;
}) {
  const [kind, setKind] = useState("恐惧");
  const [text, setText] = useState("");
  const [id, setId] = useState("");
  const [recipient, setRecipient] = useState("");
  const [clue, setClue] = useState("");
  const [sentTo, setSentTo] = useState("");
  const target = investigators.find(c => c.id === recipient);
  async function sendClue(event: FormEvent) {
    event.preventDefault();
    if (disabled || !target || !clue.trim()) return;
    if (await send("/coc/keeper", {op: "clue", actor_id: target.id, text: clue.trim()})) {
      setClue("");
      setSentTo(target.name);
    }
  }
  return <section className="coc-panel">
    <form className="coc-panel" onSubmit={sendClue}>
      <h3>私发线索</h3>
      <label>接收调查员
        <select value={target?.id ?? ""} onChange={e => {setRecipient(e.target.value); setSentTo("");}} required>
          <option value="">请选择调查员</option>
          {investigators.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </label>
      <label>私有消息
        <textarea rows={3} maxLength={2000} value={clue} onChange={e => {setClue(e.target.value); setSentTo("");}} required />
      </label>
      <button className="primary" disabled={disabled || !target || !clue.trim()}>发送私有线索</button>
      {sentTo && <p role="status">线索已发送给 {sentTo}。</p>}
    </form>
    <h3>守秘人裁定</h3>
    {choices.length > 0 && <div className="coc-actions">
      <select aria-label="疯狂状态调查员" value={id || choices[0].id} onChange={e => setId(e.target.value)}>
        {choices.map(c => <option key={c.id} value={c.id}>{c.name} · {c.status}</option>)}
      </select>
      <select aria-label="疯狂表现类型" value={kind} onChange={e => setKind(e.target.value)}>
        {["恐惧", "躁狂", "逃避", "僵住", "失忆", "幻觉", "其他"].map(k => <option key={k}>{k}</option>)}
      </select>
      <textarea aria-label="疯狂表现" maxLength={1000} value={text} onChange={e => setText(e.target.value)} />
      <button className="secondary" disabled={disabled || !text.trim()} onClick={async () => {
        if (await send("/coc/keeper", {op: "madness", actor_id: id || choices[0].id, kind, text: text.trim()})) setText("");
      }}>指定表现</button>
    </div>}
    <button className="secondary" disabled={disabled} onClick={() => send("/coc/keeper", {op: "growth", reason: "主持者确认调查告一段落。"})}>结算已标记的技能成长</button>
  </section>;
}
