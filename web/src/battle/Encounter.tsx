import {PsionicObjects} from "../psionic-objects";
import {CommonActions} from "../common-actions";
import {RuleState} from "../rule-state";
import {RuleDecisions} from "../rule-decisions";
import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Flame,
  Swords,
  Move,
  Shield,
  SkipForward,
  WandSparkles,
  Dices,
  Users,
  LogOut,
  Plus,
  Play,
  RotateCcw,
  ArrowLeft,
  Crosshair,
  Bot,
  ScrollText,
  Backpack,
} from "lucide-react";
import {FeatureActions} from "../class-abilities";
import {SpellAllocation, allocationEntries, validAllocation, type SpellAllocations} from "../spell-allocations";
export {FeatureActions} from "../class-abilities";
import { PendingLevelUps } from "../dnd";
import { requestId } from "../request-id";
import "./style.css";
import {InventoryPanel,ItemIcon} from "../inventory";
import {center as hexCenter, polygon as hexPolygon, extent as hexExtent} from "./hex";
import {
  spellName,
  spellDetails,
  deathStatus,
  ruleText,
  actionNames,
} from "./labels";

type Unit = {
  id: string;
  name: string;
  hp: number;
  max_hp: number;
  ac: number;
  owner: string | null;
  mode: string;
  can_control?: boolean;
  control_version: number;
  profile_id: string;
  dnd: any;
  conditions: string[];
};
type Point = { x: number; y: number };
const implemented = new Set([
  "cure-wounds",
  "healing-word",
  "magic-missile",
  "fire-bolt",
  "ray-of-frost",
  "eldritch-blast",
  "guiding-bolt",
  "fireball",
  "burning-hands",
  "sacred-flame",
  "bless",
  "poison-spray", "inflict-wounds", "vicious-mockery", "heal", "mage-armor",
]);
async function api(path: string, body?: unknown, method?: string) {
  const response = await fetch("/api" + path, {
    method: method || (body === undefined ? "GET" : "POST"),
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string" ? data.detail : "请求参数无效",
    );
  return data;
}

export function BattleLab({embeddedRoomId,onReturnToStory,onChange}: {embeddedRoomId?:string;onReturnToStory?:()=>void;onChange?:()=>void} = {}) {
  const [boot, setBoot] = useState<any>(null),
    [room, setRoom] = useState<any>(null),
    [catalog, setCatalog] = useState<any>(null);
  const [error, setError] = useState(""),
    [pending, setPending] = useState(false),
    [register, setRegister] = useState(false);
  const [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [name, setName] = useState("高台上的伏击"),
    [premise, setPremise] = useState(
      "庭院与高台之间有楼梯通道。弓手在高台，守卫守住通道。请生成六边形地图，以独立直线墙和窗／护栏设置障碍，保留楼梯通路。",
    );
  const [profile, setProfile] = useState("demo"),
    [companion, setCompanion] = useState("demo"),
    [mode, setMode] = useState("move"),
    [weapon, setWeapon] = useState(""),
    [spell, setSpell] = useState(""),
    [slot, setSlot] = useState(0),
    [selected, setSelected] = useState("");
  const [attackKind,setAttackKind]=useState("weapon"),[attackMode,setAttackMode]=useState("auto"),[attackHand,setAttackHand]=useState(""),[twoHands,setTwoHands]=useState(false),[unarmedDamage,setUnarmedDamage]=useState("auto"),[useMastery,setUseMastery]=useState(false),[masteryChoice,setMasteryChoice]=useState(""),[pushDistance,setPushDistance]=useState("ft10");
  const [sculptTargets,setSculptTargets]=useState<string[]>([]);
  const [spellTargets,setSpellTargets]=useState<string[]>([]),[castValues,setCastValues]=useState<Record<string,string>>({});
  const [excludedAreaTargets,setExcludedAreaTargets]=useState<string[]>([]);
  const [itemId,setItemId]=useState(""),[inventoryOpen,setInventoryOpen]=useState(false);
  const [handoff, setHandoff] = useState(
      "跟随队伍，优先保护同伴，谨慎使用资源。",
    ),
    [invite, setInvite] = useState(""),
    [jsonConfig, setJsonConfig] = useState(""),
    [showConfig, setShowConfig] = useState(false),
    [notice, setNotice] = useState("");
  const [importBundle, setImportBundle] = useState<any>(null),
    [importName, setImportName] = useState(""),
    [importProfile, setImportProfile] = useState("demo"),
    [rehearsal, setRehearsal] = useState(false);
  const [aim, setAim] = useState<Point | null>(null),
    [aimLocked, setAimLocked] = useState(false),
    [preview, setPreview] = useState<any>(null),
    [previewError, setPreviewError] = useState(""),
    [previewBusy, setPreviewBusy] = useState(false);
  const previewSequence = useRef(0);
  const roomId = useRef("");
  const refreshBoot = useCallback(async () => {
    const data = await api("/bootstrap");
    setBoot(data);
    return data;
  }, []);
  const load = useCallback(async (id: string) => {
    const data = await api("/rooms/" + id + "/battle/view");
    if (roomId.current === id) setRoom(data);
    return data;
  }, []);
  useEffect(() => {
    refreshBoot().catch((e) => setError(e.message));
    api("/dnd/catalog")
      .then(setCatalog)
      .catch(() => {});
  }, [refreshBoot]);
  useEffect(() => {
    if (!room) return;
    const timer = setInterval(
      () => load(room.id).catch((e) => setError(e.message)),
      1500,
    );
    return () => clearInterval(timer);
  }, [room?.id, load]);
  useEffect(() => {
    if (!embeddedRoomId) return;
    roomId.current = embeddedRoomId;
    setRoom(null);
    load(embeddedRoomId).catch(e=>setError(e.message));
    return ()=>{roomId.current="";};
  }, [embeddedRoomId,load]);
  const all: Unit[] = room
    ? [...room.characters, ...(room.combat?.enemies || []), ...(room.rule_entities || [])]
    : [];
  const battle = room?.combat,
    active = !!battle?.active,
    current = all.find(
      (c) =>
        c.id === (battle?.reaction?.reactor || battle?.order?.[battle.index]),
    );
  const mine: Unit | undefined = room?.characters.find(
    (c: Unit) => c.can_control,
  );
  const canAct =
    !!room?.battle_controller?.can_act &&
    active &&
    !room?.busy &&
    !room?.paused && !room?.rule_windows?.length;
  const budget = current ? battle?.budgets[current.id] : null;
  const selectedItem=room?.usable_items?.find((i:any)=>i.item_id===itemId);
  const targetingSpell=mode==="use_item" ? selectedItem?.spell_id : spell;
  const aimsAtMap = !!room?.spell_specs?.[targetingSpell]?.requires_point || ["fireball", "burning-hands"].includes(targetingSpell);
  const supportedSpell = (id:string) => implemented.has(id) || !!room?.spell_specs?.[id];
  const spellSpec=room?.spell_specs?.[spell];
  const selectedSpell = catalog?.spells.find((entry: any) => entry.id === spell);
  const selectableArea = mode === "cast" && !!spellSpec?.area_selectable;
  const selectedAreaTargets = (preview?.targets || []).filter((id:string)=>!excludedAreaTargets.includes(id));
  const selfArea = mode === "cast" && !aimsAtMap && spellSpec?.geometry?.origin === "actor";
  const spellLevel=spellSpec?.level ?? spellDetails[spell]?.level ?? 0;
  const multipleSpell=!!spellSpec?.multiple_targets && !aimsAtMap;
  const extraSpellParameters=spellSpec?.parameters||[];
  const [spellAllocations,setSpellAllocations]=useState<SpellAllocations>({});
  const eligibleSpellTargets=spellTargets.filter(id=>(preview?.targets||[]).includes(id));
  const spellParameters:Record<string,unknown>=Object.fromEntries(extraSpellParameters.filter((p:any)=>p.kind!=='allocation').flatMap((p:any)=>{
    const value=['integer','number'].includes(p.kind)?Number(castValues[p.id]??p.default??p.minimum??1):(p.options?.includes(castValues[p.id])?castValues[p.id]:p.options?.[0]||'');
    return p.required===false&&value===''?[]:[[p.id,value]];
  }));
  let invalidSpellAllocation=false;
  for(const p of extraSpellParameters.filter((p:any)=>p.kind==='allocation')){
    if(eligibleSpellTargets.length>1){
      const entries=allocationEntries(spellAllocations,p.id,eligibleSpellTargets);
      spellParameters[p.id]=entries;
      if(!validAllocation(entries,preview?.allocation_counts?.[p.id]||0))invalidSpellAllocation=true;
    }
  }
  useEffect(()=>{setSpellTargets([]);setCastValues({});setSpellAllocations({});},[spell,current?.id]);
  useEffect(()=>{setExcludedAreaTargets([]);},[spell,current?.id,mode,aim?.x,aim?.y]);

  useEffect(()=>{
    if(room?.usable_items && !room.usable_items.some((i:any)=>i.item_id===itemId))setItemId(room.usable_items.find((i:any)=>i.available)?.item_id || room.usable_items[0]?.item_id || "");
    if(room?.available_weapons && !room.available_weapons.some((w:any)=>w.id===weapon))setWeapon(room.available_weapons[0]?.id || "unarmed");
  },[current?.id,JSON.stringify(room?.usable_items),JSON.stringify(room?.available_weapons)]);
  useEffect(() => {
    setWeapon(current?.dnd?.weapons?.[0] || "");
    setAttackKind("weapon");setAttackMode("auto");setAttackHand("");setTwoHands(false);setUnarmedDamage("auto");setUseMastery(false);setMasteryChoice("");setPushDistance("ft10");
    setSpell(
      current?.dnd?.prepared?.find((id: string) => supportedSpell(id)) || "",
    );
    setSlot(0);
    setSculptTargets([]);
    setSelected("");
  }, [current?.id]);
  useEffect(() => {
    setAim(null);
    setAimLocked(false);
    setPreview(null);
    setPreviewError("");
  }, [current?.id, mode, weapon, spell, slot, itemId]);
  useEffect(() => {
    const seq = ++previewSequence.current;
    if (
      !room ||
      !active ||
      !current ||
      !canAct ||
      battle?.reaction ||
      (mode === "cast" && !spell) || (mode==="use_item" && !itemId)
    ) {
      setPreview(null);
      setPreviewBusy(false);
      setPreviewError("");
      return;
    }
    setPreviewBusy(true);
    setPreviewError("");
    const timer = setTimeout(() => {
      api("/rooms/" + room.id + "/battle/preview", {
        actor_id: current.id,
        turn_id: battle.turn_id,
        mode,
        to: aim,
        weapon: ["grapple","shove"].includes(attackKind)?"unarmed":weapon || undefined,
        ...(attackMode!=="auto"?{attack_mode:attackMode}:{}),
        spell: mode==="use_item" ? undefined : spell || undefined,
        item_id: mode==="use_item" ? itemId : undefined,
        slot_level: mode==="use_item" ? 0 : slot,
        ...(mode==="cast" ? {parameters:Object.fromEntries(Object.entries(spellParameters).filter(([id])=>!extraSpellParameters.some((p:any)=>p.id===id&&p.kind==='allocation')))} : {}),
      })
        .then((data) => {
          if (previewSequence.current === seq) {
            setPreview(data);
            setPreviewError("");
          }
        })
        .catch((e) => {
          if (previewSequence.current === seq) {
            setPreview(null);
            setPreviewError(e.message);
          }
        })
        .finally(() => {
          if (previewSequence.current === seq) setPreviewBusy(false);
        });
    }, 100);
    return () => {
      clearTimeout(timer);
      ++previewSequence.current;
    };
  }, [
    room?.id,
    room?.revision,
    current?.id,
    battle?.turn_id,
    battle?.reaction?.id,
    canAct,
    active,
    mode,
    weapon,
    attackKind,attackMode,
    spell,
    slot,
    itemId,
    aim?.x,
    aim?.y,
    JSON.stringify(Object.fromEntries(Object.entries(spellParameters).filter(([id])=>!extraSpellParameters.some((p:any)=>p.id===id&&p.kind==='allocation')))),
  ]);
  function pointAt(point: Point, lock = false) {
    if (!canAct || pending || battle?.reaction) return;
    if (
      mode !== "move" &&
      !(["cast","use_item"].includes(mode) && aimsAtMap)
    )
      return;
    if (aimLocked && !lock) return;
    setAim(point);
    if (lock) setAimLocked(true);
  }
  async function confirmAim() {
    if (
      !preview ||
      previewBusy ||
      (!selfArea && (!aimLocked || !aim)) ||
      preview.actor_id !== current?.id
    )
      return;
    await run(() =>
      mode === "move"
        ? command({ op: "move", to: aim, preview_revision: preview.revision })
        : command({
            op: mode==="use_item" ? "use_item" : "cast",
            ...(mode==="use_item" ? {item_id:itemId} : {spell,slot_level:slot,sculpt_targets:sculptTargets,...(extraSpellParameters.length?{parameters:spellParameters}:{})}),
            ...(selfArea ? {targets: []} : {target_point: aim}),
            ...(selectableArea ? {targets: selectedAreaTargets} : {}),
            preview_revision: preview.revision,
          }),
    );
    setAim(null);
    setAimLocked(false);
    setPreview(null);
  }
  async function run(work: () => Promise<unknown>) {
    setPending(true);
    setError("");
    try {
      await work();
      if (roomId.current) await load(roomId.current);
      onChange?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(false);
    }
  }
  async function open(id: string) {
    setShowConfig(false);
    setRehearsal(false);
    roomId.current = id;
    setRoom(null);
    await load(id);
    api("/dnd/catalog")
      .then(setCatalog)
      .catch(() => {});
  }
  async function command(value: any) {
    await api("/rooms/" + room.id + "/dnd/command", {
      request_id: requestId(),
      command: { actor_id: current?.id, turn_id: battle?.turn_id, ...value },
    });
  }
  async function authenticate(e: React.FormEvent) {
    e.preventDefault();
    await run(async () => {
      await api("/auth/" + (register ? "register" : "login"), {
        username,
        password,
      });
      setPassword("");
      await refreshBoot();
      setCatalog(await api("/dnd/catalog"));
      const code = new URLSearchParams(location.search).get("invite");
      if (code) {
        const result = await api("/join", { code });
        history.replaceState({}, "", location.pathname);
        await refreshBoot();
        await open(result.room_id);
      }
    });
  }
  async function create(e: React.FormEvent) {
    e.preventDefault();
    await run(async () => {
      const created = await api("/rooms", {
        name,
        premise,
        dm_profile: profile,
        prepare_party: false,
      });
      for (const c of created.characters.filter((c: Unit) => c.mode === "ai"))
        await api("/rooms/" + created.id + "/control/" + c.id, {
          mode: "ai",
          version: c.control_version,
          profile_id: companion,
          handoff: "",
        });
      await refreshBoot();
      await open(created.id);
    });
  }
  async function cell(point: Point) {
    pointAt(point, true);
  }
  async function choose(unit: Unit) {
    setSelected(unit.id);
    if (!canAct || pending || battle?.reaction) return;
    if (selfArea) return;
    if (mode === "move") {
      pointAt(battle.positions[unit.id], true);
      return;
    }
    if (["cast","use_item"].includes(mode) && aimsAtMap) {
      pointAt(battle.positions[unit.id], true);
      return;
    }
    if (mode === "cast" && multipleSpell) {
      setSpellTargets(old=>old.includes(unit.id)?old.filter(id=>id!==unit.id):[...old,unit.id]);
      return;
    }
    if (mode === "rescue") {
      await run(() => command({ op: "stabilize", target_id: unit.id }));
      return;
    }
    if(mode==="use_item") {
      await run(()=>command({op:"use_item",item_id:itemId,target_id:unit.id,targets:[unit.id],preview_revision:preview?.revision}));
      return;
    }
    if (mode === "attack") {
      const parameters:Record<string,unknown>={};
      if(attackKind!=="weapon")parameters.attack_kind=attackKind;
      if(attackMode!=="auto")parameters.attack_mode=attackMode;
      if(attackHand)parameters.hand=attackHand;
      if(useMastery){parameters.mastery="on";if(masteryChoice)parameters.mastery_choice=masteryChoice;parameters.push_distance=pushDistance;}
      if(twoHands)parameters.versatile="on";
      if(unarmedDamage!=="auto")parameters.unarmed_damage=unarmedDamage;
      await run(() => command({ op: ["grapple","shove"].includes(attackKind)?"unarmed":"attack", ...(["grapple","shove"].includes(attackKind)?{choice:attackKind}:{}), target_id: unit.id, weapon, ...(Object.keys(parameters).length?{parameters}:{}) }));
    }
    else if (mode === "cast" && !aimsAtMap)
      await run(() =>
        command({ op: "cast", spell, slot_level: slot, targets: [unit.id], ...(extraSpellParameters.length?{parameters:Object.fromEntries(Object.entries(spellParameters).filter(([id])=>!extraSpellParameters.some((p:any)=>p.id===id&&p.kind==='allocation')))}:{}) }),
      );
  }
  const message = (text: string) => setNotice(text);
  if (!boot || (embeddedRoomId && !room))
    return (
      <div className="battle-ui loading">
        正在载入战斗…{error && <p>{error}</p>}
      </div>
    );
  return (
    <div className={"battle-ui lab"+(embeddedRoomId ? " embedded-battle" : "")}>
      {room && <><RuleDecisions key={room.rule_windows?.[0]?.id} room={room} onChange={()=>load(room.id)}/><RuleState room={room} onChange={()=>load(room.id)}/></>}
      {!embeddedRoomId && <header className="top">
        <div className="brand">
          <Flame size={23} />
          <span>
            余烬桌<small>战斗实验室 / TACTICAL LAB</small>
          </span>
        </div>
        <span className="lab-tag">独立测试 · 8766</span>
        {boot.authenticated && (
          <>
            <span className="account">{boot.account.display_name}</span>
            <button
              aria-label="退出登录"
              onClick={() =>
                run(async () => {
                  await api("/auth/logout", {});
                  roomId.current = "";
                  setRoom(null);
                  await refreshBoot();
                })
              }
            >
              <LogOut size={16} />
            </button>
          </>
        )}
      </header>}
      {error && (
        <div className="toast error" role="alert">
          {error}
          <button onClick={() => setError("")}>×</button>
        </div>
      )}
      {notice && (
        <div className="toast" role="status">
          {notice}
          <button onClick={() => setNotice("")}>×</button>
        </div>
      )}
      {!boot.authenticated ? (
        <main className="auth">
          <div className="eyebrow">A NEW WAY TO FIGHT</div>
          <h1>每一步，都算数。</h1>
          <p>在地图上移动、选择目标，让服务器掷骰，让队友与敌人自行决策。</p>
          <form onSubmit={authenticate} className="panel">
            <h2>{register ? "注册测试账号" : "进入战斗实验室"}</h2>
            <p className="muted">
              首次启动会复制主服务的账号与模型配置。测试战役和登录状态独立保存。
            </p>
            <label>
              账号
              <input
                autoComplete="username"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </label>
            <label>
              密码
              <input
                type="password"
                autoComplete={register ? "new-password" : "current-password"}
                required
                minLength={8}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <button className="primary" disabled={pending}>
              {register ? "注册并进入" : "登录"}
            </button>
            <button type="button" onClick={() => setRegister(!register)}>
              {register ? "使用已有账号" : "创建测试账号"}
            </button>
          </form>
        </main>
      ) : !room ? (
        <main className="lobby">
          <div>
            <div className="eyebrow">TACTICAL PLAYGROUND</div>
            <h1>战场，由你落子。</h1>
            <p className="muted">独立存档 · AI 自动回合 · 服务器结算</p>
            <div className="room-list">
              {boot.rooms.map((r: any) => (
                <button
                  className="room-card"
                  key={r.id}
                  onClick={() => run(() => open(r.id))}
                >
                  <Swords />
                  <strong>{r.name}</strong>
                  <span>{r.is_host ? "主持" : "玩家"} · 进入战场 →</span>
                </button>
              ))}
            </div>
            <form
              className="panel join"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  const r = await api("/join", { code: invite });
                  await refreshBoot();
                  await open(r.room_id);
                });
              }}
            >
              <label>
                加入朋友的测试战役
                <input
                  value={invite}
                  onChange={(e) => setInvite(e.target.value)}
                  placeholder="粘贴邀请码"
                />
              </label>
              <button disabled={!invite || pending}>加入战役</button>
            </form>
            <form
              className="panel join"
              onSubmit={(e) => {
                e.preventDefault();
                run(async () => {
                  const restored = await api("/restore", {
                    name: importName,
                    bundle: importBundle,
                    dm_profile: importProfile,
                  });
                  await refreshBoot();
                  await open(restored.id);
                  setImportBundle(null);
                });
              }}
            >
              <h2>导入战役存档</h2>
              <label>
                选择 campaign.json
                <input
                  type="file"
                  accept=".json,application/json"
                  disabled={pending}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    setImportBundle(null);
                    if (!file) return;
                    run(async () => {
                      if (file.size > 20 * 1024 * 1024)
                        throw new Error("存档超过20MB，请先检查文件");
                      const bundle = JSON.parse(await file.text());
                      if (
                        bundle.format !== "ai-gm-web-0.1" ||
                        !Array.isArray(bundle.characters)
                      )
                        throw new Error("请选择本应用导出的战役JSON");
                      setImportName(
                        (bundle.name || "导入战役") + " · 实验室副本",
                      );
                      setImportBundle(bundle);
                    });
                  }}
                />
              </label>
              {importBundle && (
                <>
                  <p className="muted">
                    {importBundle.characters.length} 名队员 ·{" "}
                    {importBundle.combat?.enemies?.length || 0} 名旧敌人。
                    {importBundle.combat?.map
                      ? "已包含地图与站位。"
                      : "没有地图与站位，导入后可基于旧敌人重新演练。"}
                  </p>
                  <label>
                    副本名称
                    <input
                      required
                      value={importName}
                      onChange={(e) => setImportName(e.target.value)}
                    />
                  </label>
                  <label>
                    导入后的模型
                    <select
                      value={importProfile}
                      onChange={(e) => setImportProfile(e.target.value)}
                    >
                      {boot.profiles.map((p: any) => (
                        <option key={p.id} value={p.id}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <p className="muted">
                    新建独立副本，保留角色、资源和剧情；绑定你的一位角色，其余角色需重新邀请。DM和托管队友先统一使用所选模型。
                  </p>
                  <button
                    className="primary"
                    disabled={pending || !importName.trim()}
                  >
                    导入为实验室副本
                  </button>
                </>
              )}
            </form>
          </div>
          <form className="panel create" onSubmit={create}>
            <h2>
              <Plus size={18} />
              新建测试战役
            </h2>
            <label>
              战役名称
              <input
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              战场要求
              <textarea
                rows={5}
                value={premise}
                onChange={(e) => setPremise(e.target.value)}
              />
            </label>
            <label>
              AI DM / 敌方模型
              <select
                value={profile}
                onChange={(e) => setProfile(e.target.value)}
              >
                {boot.profiles.map((p: any) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              AI 队友模型
              <select
                value={companion}
                onChange={(e) => setCompanion(e.target.value)}
              >
                {boot.profiles.map((p: any) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <p className="muted">
              实验室使用推荐角色卡，优先测试地图战斗。选择离线演示可免模型费用体验流程。
            </p>
            <button className="primary" disabled={pending}>
              <Swords size={16} />
              建立独立战役
            </button>
          </form>
        </main>
      ) : (
        <>
          <PendingLevelUps room={room} onChange={async () => {const data = await load(room.id); onChange?.(); return data;}} />
          <div className="battle-heading">
            <button
              onClick={() => {
                if (embeddedRoomId) { onReturnToStory?.(); return; }
                roomId.current = "";
                setRoom(null);
                refreshBoot();
              }}
            >
              <ArrowLeft size={16} />
              {embeddedRoomId ? "返回剧情" : "大厅"}
            </button>
            <div>
              <div className="eyebrow">ENCOUNTER</div>
              <h1>{room.name}</h1>
            </div>
            <button onClick={()=>setInventoryOpen(v=>!v)}><Backpack size={16}/>背包与装备</button>
            <div className="status">
              {room.busy ? (
                <>
                  <span className="pulse" />
                  {room.activity}
                </>
              ) : active ? (
                battle.reaction ? (
                  "等待借机攻击决定"
                ) : (
                  `等待 ${current?.name} 行动`
                )
              ) : battle?.outcome === "victory" ? (
                "战斗胜利"
              ) : battle?.outcome === "defeat" ? (
                (battle.end_reason ? "特殊条件触发：失败" : "队伍失去战斗能力")
              ) : battle?.outcome === "ended" ? (
                "交战结束"
              ) : (
                "等待建立战场"
              )}
            </div>
            {room.is_host && (
              <button
                onClick={() =>
                  run(() => api("/rooms/" + room.id + "/pause", {}))
                }
              >
                {room.paused ? "恢复战斗" : "暂停"}
              </button>
            )}
          </div>
          <BattleEndConditions battle={battle} units={all} />
          {room.is_host && active && (
            <div className="lab-stop">
              <button
                onClick={() =>
                  run(() => api("/rooms/" + room.id + "/battle/abort", {}))
                }
              >
                {embeddedRoomId ? "中止战斗并交回DM（保留记录）" : "结束本次测试（保留记录）"}
              </button>
            </div>
          )}
          {inventoryOpen && <section className="panel encounter-inventory"><InventoryPanel room={room} characterId={mine?.id || room.characters[0]?.id} onChange={async()=>{await load(room.id);onChange?.();}}/></section>}
          {!battle?.map ? (embeddedRoomId ? <section className="panel"><h2>当前处于剧情阶段</h2><p>需要战斗时，DM会建立战场并自动切换到地图。</p><button onClick={onReturnToStory}>返回剧情</button></section> : (
            <main className="setup">
              <section className="panel">
                <Swords size={40} />
                <h2>先建立一处真正的战场</h2>
                <p>
                  AI DM 配置六边形区域、直线墙／门窗、敌人和站位，服务器生成行动顺序。
                </p>
                {battle?.enemies?.length > 0 && (
                  <p className="muted">
                    旧战斗{battle.active ? "尚未结束" : "已结束"}，保留了{" "}
                    {battle.enemies.length}{" "}
                    名敌人，但没有地图站位。重新演练会恢复敌人最大HP，并重新生成站位和先攻；队伍保留导入资源。
                  </p>
                )}
                {room.is_host ? (
                  <div className="setup-actions">
                    {battle?.enemies?.length > 0 && (
                      <button
                        disabled={pending || room.busy || room.paused}
                        onClick={() =>
                          run(async () => {
                            setJsonConfig(
                              JSON.stringify(
                                await api(
                                  "/rooms/" +
                                    room.id +
                                    "/battle/legacy-template",
                                ),
                                null,
                                2,
                              ),
                            );
                            setRehearsal(true);
                            setShowConfig(true);
                          })
                        }
                      >
                        用原敌人重新演练
                      </button>
                    )}
                    <button
                      className="primary"
                      disabled={
                        pending ||
                        room.busy ||
                        room.paused ||
                        room.dm_profile === "demo"
                      }
                      onClick={() =>
                        run(() => api("/rooms/" + room.id + "/battle/generate", {}))
                      }
                    >
                      <Bot size={17} />让 AI DM 生成战场
                    </button>
                    <button
                      disabled={pending || room.busy || room.paused}
                      onClick={() =>
                        run(() =>
                          api("/rooms/" + room.id + "/battle/example", {}),
                        )
                      }
                    >
                      <Play size={16} />
                      载入高台示例
                    </button>
                    <button
                      onClick={() =>
                        run(async () => {
                          setJsonConfig(
                            JSON.stringify(
                              await api(
                                "/rooms/" + room.id + "/battle/template",
                              ),
                              null,
                              2,
                            ),
                          );
                          setRehearsal(false);
                          setShowConfig(true);
                        })
                      }
                    >
                      编辑结构化配置
                    </button>
                  </div>
                ) : (
                  <p>等待本团主持或 AI DM 建立战场。</p>
                )}
                {room.dm_profile === "demo" && (
                  <p className="muted">
                    离线演示使用固定决策；真实 AI 生成需要选择已配置的工具模型。
                  </p>
                )}
                {room.error && room.is_host && (
                  <button
                    onClick={() =>
                      run(() => api("/rooms/" + room.id + "/battle/retry", {}))
                    }
                  >
                    清除错误并重试
                  </button>
                )}
                {showConfig && (
                  <>
                    <textarea
                      className="json"
                      rows={16}
                      value={jsonConfig}
                      onChange={(e) => setJsonConfig(e.target.value)}
                    />
                    <button
                      onClick={() =>
                        run(() =>
                          rehearsal
                            ? api("/rooms/" + room.id + "/battle/rehearse", {
                                request_id: requestId(),
                                command: JSON.parse(jsonConfig),
                              })
                            : command(JSON.parse(jsonConfig)),
                        )
                      }
                    >
                      {rehearsal ? "确认配置并开始新演练" : "校验并创建地图"}
                    </button>
                  </>
                )}
              </section>
              <Party
                units={room.characters}
                mine={mine}
                room={room}
                run={run}
                api={api}
                message={message}
              />
            </main>
          )) : (
            <main className="battle-layout">
              <section className="field-column">
                <div className="initiative" aria-label="行动顺序">
                  {battle.order.map((id: string) => {
                    const c = all.find((a) => a.id === id)!;
                    return (
                      <button
                        key={id}
                        className={
                          (current?.id === id ? "current " : "") +
                          (c.hp <= 0 ? "down " : "") +
                          ((c as any).summon?.team === "party" ? "ally" : c.dnd.npc ? "enemy" : "ally")
                        }
                        onClick={() => setSelected(id)}
                      >
                        <span>{c.dnd.npc ? "敌" : "友"}</span>
                        <strong>{c.name}</strong>
                        <small>
                          {c.hp}/{c.max_hp}
                        </small>
                        {c.hp <= 0 && (
                          <small className="death-status">
                            {deathStatus(c)}
                          </small>
                        )}
                      </button>
                    );
                  })}
                </div>
                <div className="map-toolbar">
                  <span>
                    第 <b>{battle.end_reason?.condition?.trigger === "rounds_completed" ? battle.end_reason.completed_rounds : battle.round}</b> 轮{!active && "结束"}
                  </span>
                  <span>相邻格 5 ft · 六向移动</span>
                  <span className="legend">
                    <i />
                    地面 <i className="high" />
                    高台 <i className="wall" />
                    直线墙／门窗
                  </span>
                </div>
                <BattleMap
                  battle={battle}
                  units={all}
                  current={current}
                  selected={selected}
                  reachable={canAct && mode === "move" ? room.reachable : []}
                  geometry={room.target_geometry || {}}
                  mode={mode}
                  canAct={canAct && !pending && !battle.reaction}
                  onDoor={(wall: any) => canAct && !pending && !battle.reaction && run(() => command({op:"door",obstacle_id:wall.id,open:!wall.is_open}))}
                  onCell={cell}
                  onUnit={choose}
                  onAim={(p: Point) => pointAt(p)}
                  preview={preview}
                  lastMove={
                    [...room.events]
                      .reverse()
                      .find(
                        (e: any) =>
                          e.operation === "move" &&
                          e.character_id === current?.id &&
                          e.seq >
                            ([...room.events]
                              .reverse()
                              .find((v: any) => v.operation === "start_combat")
                              ?.seq || 0),
                      )?.result
                  }
                />
                <div className="map-help">
                  {mode === "move"
                    ? "悬停查看路线，点击格子锁定后确认移动；红色标记提示离开敌方威胁范围。"
                    : mode === "attack"
                      ? "点击单位执行武器攻击，命中和伤害由服务器掷骰。"
                      : ["fireball", "burning-hands"].includes(spell)
                        ? "悬停预览范围，点击锁定中心／方向后确认施法；橙色范围包含友军。"
                        : mode === "rescue"
                          ? "点击5英尺内的倒地队友急救；医药DC10，消耗协助动作，只稳定、不恢复HP。"
                          : "点击单位施法，可用治疗法术救起0 HP队友。"}{" "}
                  <span>高度不会直接赋予优势；楼梯另计高度成本。</span>
                </div>
                <div className="geometry-preview" aria-live="polite">
                  {previewBusy && <span>正在计算路线与范围…</span>}
                  {previewError && (
                    <span className="preview-warning">{previewError}</span>
                  )}
                  {preview && mode === "move" && preview.path?.length > 0 && (
                    <>
                      <strong>
                        路线 {preview.cost_ft} 英尺 · 移动后剩余{" "}
                        {preview.movement_remaining} 英尺
                      </strong>
                      <span
                        className={
                          preview.risks?.length ? "preview-warning" : ""
                        }
                      >
                        {preview.risks?.length
                          ? "可能触发借机攻击：" +
                            preview.risks
                              .map(
                                (r: any) =>
                                  all.find((a) => a.id === r.reactor_id)
                                    ?.name || "敌人",
                              )
                              .join("、")
                          : "此路线未发现可触发的借机攻击"}
                      </span>
                      <button
                        className="primary"
                        disabled={
                          !aimLocked || previewBusy || pending || !canAct
                        }
                        onClick={confirmAim}
                      >
                        确认移动
                      </button>
                    </>
                  )}
                  {preview && mode === "attack" && (
                    <span>
                      {preview.name} · 正常射程／触及 {preview.normal_range_ft}{" "}
                      英尺 · 最远 {preview.max_range_ft}{" "}
                      英尺。金色为长射程（劣势），灰暗处被遮挡或超出范围。
                    </span>
                  )}
                  {preview && (mode === "cast" || mode==="use_item" && selectedItem?.effect==="scroll") && (
                    <>
                      <span>
                        {preview.name} ·{" "}
                        {preview.shape === "cone"
                          ? "自身起点，15英尺锥形"
                          : `施法射程 ${preview.range_ft} 英尺`}
                        {preview.radius_ft && preview.shape === "sphere"
                          ? ` · 影响半径 ${preview.radius_ft} 英尺`
                          : ""}{" "}
                        ·{" "}
                        {preview.slots?.level
                          ? `${preview.slots.level}环剩余 ${preview.slots.remaining}/${preview.slots.max}`
                          : "戏法不消耗法术位"}
                      </span>
                      {!preview.has_slot && (
                        <strong className="preview-warning">
                          所选环阶法术位不足或环阶不合法
                        </strong>
                      )}
                      {(preview.area_cells?.length > 0 || selfArea) && (
                        <>
                          <span
                            className={
                              preview.friendly_targets?.length
                                ? "preview-warning"
                                : ""
                            }
                          >
                            影响 {preview.targets?.length || 0} 个单位
                            {preview.friendly_targets?.length
                              ? `，包含 ${preview.friendly_targets.length} 名友军`
                              : ""}
                          </span>
                          {selectableArea && <fieldset><legend>选择区域内受术生物（{selectedAreaTargets.length}）</legend>{all.filter(unit=>(preview.targets || []).includes(unit.id)).map(unit=><label key={unit.id}><input type="checkbox" aria-label={`选择区域目标${unit.name}`} checked={selectedAreaTargets.includes(unit.id)} onChange={e=>setExcludedAreaTargets(e.target.checked?excludedAreaTargets.filter(id=>id!==unit.id):[...excludedAreaTargets,unit.id])}/>{unit.name}</label>)}</fieldset>}
                          <button
                            className="primary"
                            disabled={
                              (!selfArea && !aimLocked) ||
                              previewBusy ||
                              pending ||
                              !canAct ||
                              !preview.has_slot ||
                              (!selfArea && !selectableArea && !preview.targets?.length)
                            }
                            onClick={confirmAim}
                          >
                            {(selectableArea ? selectedAreaTargets.some((id:string)=>preview.friendly_targets?.includes(id)) : preview.friendly_targets?.length)
                              ? "确认施法（涉及友军）"
                              : "确认施法"}
                          </button>
                        </>
                      )}
                    </>
                  )}
                  {preview && mode === "rescue" && (
                    <span>
                      急救距离5英尺 · 医药检定DC10 · 绿色边框为可急救队友
                    </span>
                  )}
                  {aimLocked && (
                    <button
                      onClick={() => {
                        setAim(null);
                        setAimLocked(false);
                      }}
                    >
                      重选目标
                    </button>
                  )}
                </div>
                {active && battle.phase === "rescue" && (
                  <div className="phase-note">
                    敌方已失去战斗能力，先救援倒地队友。稳定队友不需要继续濒死豁免。
                  </div>
                )}
                {active && battle.phase === "dying" && (
                  <div className="phase-note">
                    队伍无人清醒，服务器继续处理濒死豁免，不会将0
                    HP直接判为死亡。
                  </div>
                )}
                {!embeddedRoomId && room.is_host &&
                  !active &&
                  room.characters.some(
                    (c: Unit) => c.hp === 0 && !c.dnd.death?.dead,
                  ) && (
                    <div className="phase-note">
                      还有倒地队友，可保留位置和资源继续移动、急救或治疗。
                      <button
                        onClick={() =>
                          run(() =>
                            api("/rooms/" + room.id + "/battle/care", {}),
                          )
                        }
                      >
                        继续战后救援
                      </button>
                    </div>
                  )}
                {room.is_host && active && battle.care_mode && (
                  <button
                    onClick={() =>
                      run(() =>
                        api("/rooms/" + room.id + "/battle/care/finish", {}),
                      )
                    }
                  >
                    结束战后救援（需全部稳定）
                  </button>
                )}
                <SpellSlots unit={current} />
                <div className="action-bar">
                  <div className="acting">
                    <span>
                      {current?.dnd.npc ? (
                        <Bot size={22} />
                      ) : (
                        <Shield size={22} />
                      )}
                    </span>
                    <div>
                      <strong>{current?.name || "战斗结束"}</strong>
                      <small>
                        {current?.mode === "ai"
                          ? "AI 自动决策"
                          : canAct
                            ? "你的行动窗口"
                            : "等待角色所属玩家"}
                      </small>
                    </div>
                  </div>
                  {current?.dnd.psi_air&&<p>空中位置：标高 {current.dnd.psi_air.elevation_ft.toFixed(1)} 尺。使用“飞行移动”设置格坐标与离地高度，回合结束前请降落。</p>}
                  <div className="resources">
                    <span>
                      移动 <b>{budget?.movement ?? 0} ft</b>
                    </span>
                    <span>
                      动作 <b>{budget?.action ?? 0}</b>{!!budget?.nonmagic_actions&&<small> + {budget.nonmagic_actions} 次非魔法动作</small>}
                    </span>
                    <span>
                      附赠 <b>{budget?.bonus ?? 0}</b>
                    </span>
                    <span>
                      反应 <b>{budget?.reaction ?? 0}</b>
                    </span>
                  </div>
                </div>
                {active && (
                  <section className="panel actions">
                    {(room.ground_items||[]).map((pile:any)=><button key={pile.id} disabled={!canAct||pending} onClick={()=>run(async()=>{await api(`/rooms/${room.id}/inventory/command`,{request_id:requestId(),command:{op:"collect_ground",actor_id:current?.id,turn_id:battle.turn_id,pile_id:pile.id}});await load(room.id);})}>拾取落地物品（{pile.items?.length||0}组）</button>)}
                    {current?.dnd.rule_form && <button disabled={!canAct||pending} onClick={()=>run(()=>command({op:"dismiss_form"}))}>结束变形</button>}
                    {(room.rule_entities||[]).filter((u:any)=>u.summon.source===current?.id).map((u:any)=><div key={u.id}><span>{u.name}</span><button disabled={!canAct||pending} onClick={()=>run(()=>command({op:"command_entity",target_id:u.id}))}>下达指令</button><button disabled={!canAct||pending} onClick={()=>run(()=>command({op:"dismiss_entity",target_id:u.id}))}>遣散</button></div>)}
                    {battle.reaction ? (
                      <>
                        <h3>借机攻击</h3>
                        <p>移动暂停中，等待 {current?.name} 决定。</p>
                        <button
                          className="primary"
                          disabled={!canAct || pending}
                          onClick={() =>
                            run(() =>
                              command({
                                op: "reaction",
                                reaction_id: battle.reaction.id,
                                accept: true,
                              }),
                            )
                          }
                        >
                          执行近战反应
                        </button>
                        <button
                          disabled={!canAct || pending}
                          onClick={() =>
                            run(() =>
                              command({
                                op: "reaction",
                                reaction_id: battle.reaction.id,
                                accept: false,
                              }),
                            )
                          }
                        >
                          放弃反应
                        </button>
                      </>
                    ) : (
                      <>
                        <div className="mode-tabs">
                          {[
                            ["move", "移动", Move],
                            ["attack", "攻击", Swords],
                            ["cast", "法术", WandSparkles],
                            ["rescue", "急救", Shield],
                            ["use_item", "物品", Backpack],
                          ].map(([id, title, Icon]: any) => (
                            <button
                              key={id}
                              className={mode === id ? "chosen" : ""}
                              onClick={() => setMode(id)}
                            >
                              <Icon size={17} />
                              {title}
                            </button>
                          ))}
                        </div>
                        {mode==="use_item" && <div className="item-actions"><div className="combat-item-grid">{(room.usable_items || []).map((i:any)=><button key={i.item_id} className={itemId===i.item_id?'chosen':''} title={i.unavailable_reason || i.cost_name} onClick={()=>setItemId(i.item_id)}><ItemIcon definition={{icon:i.effect==='heal'?'potion':'scroll'}} size={20}/><span>{i.name} ×{i.quantity}<small>{i.cost_name}</small></span></button>)}</div><label>可用消耗品<select aria-label="战斗消耗品" value={itemId} onChange={e=>setItemId(e.target.value)}><option value="">选择物品</option>{(room.usable_items || []).map((i:any)=><option key={i.item_id} value={i.item_id}>{i.name} ×{i.quantity} · {i.cost_name}{!i.available?' · '+i.unavailable_reason:''}</option>)}</select></label>{selectedItem?<p>{selectedItem.name} · {selectedItem.cost_name} · 剩余{selectedItem.quantity}。{selectedItem.unavailable_reason || (["fireball","burning-hands"].includes(targetingSpell)?'点击地图预览范围，然后确认使用。':'点击地图上的目标使用。')}</p>:<p>当前角色没有可用消耗品。可在背包中查看或转交物品。</p>}</div>}
                        {mode === "attack" && (
                          <><label>
                            使用武器
                            <select
                              value={weapon}
                              onChange={(e) => {setWeapon(e.target.value);setAttackMode("auto");setAttackHand("");setTwoHands(false);}}
                            >
                              {(room.available_weapons?.map((w:any)=>w.id) || current?.dnd.weapons || []).map((id: string) => (
                                <option key={id} value={id}>
                                  {id==="unarmed" ? "徒手攻击" : catalog?.weapons[id]?.name || id}
                                </option>
                              ))}
                            </select>
                          </label>
                          <label>攻击方式<select aria-label="攻击方式" value={attackKind} onChange={e=>setAttackKind(e.target.value)}><option value="weapon">普通攻击</option><option value="light_extra">轻型武器额外攻击</option><option value="grapple">擒抱</option><option value="shove">推撞倒地</option></select></label>
                          {catalog?.weapons[weapon]?.properties?.includes("thrown")&&<label>武器用法<select aria-label="武器用法" value={attackMode} onChange={e=>setAttackMode(e.target.value)}><option value="auto">自动选择</option><option value="melee">近战</option><option value="ranged">远程投掷</option></select></label>}
                          {current?.dnd.inventory_version===1&&<label>持握位置<select aria-label="持握位置" value={attackHand} onChange={e=>setAttackHand(e.target.value)}><option value="">自动选择</option><option value="main_hand">主手</option><option value="off_hand">副手</option></select></label>}
                          {catalog?.weapons[weapon]?.versatile&&<label><input type="checkbox" checked={twoHands} onChange={e=>setTwoHands(e.target.checked)}/>双手持握（多用）</label>}
                          {weapon==="unarmed"&&current?.dnd.effects?.some((e:any)=>e.type==="combat_style"&&e.spec?.unarmed_die)&&<label>徒手伤害<select aria-label="徒手伤害" value={unarmedDamage} onChange={e=>setUnarmedDamage(e.target.value)}><option value="auto">自动选择较大伤害骰</option><option value="native">原有徒手伤害</option><option value="style">徒手战斗风格</option></select></label>}
                          <label><input type="checkbox" checked={useMastery} onChange={e=>setUseMastery(e.target.checked)}/>使用已掌握的武器精通</label>
                          {useMastery&&current?.dnd.class_id==="fighter"&&current.dnd.level>=9&&<label>战术主宰<select aria-label="战术主宰" value={masteryChoice} onChange={e=>setMasteryChoice(e.target.value)}><option value="">原武器精通</option><option value="push">推离</option><option value="sap">削弱</option><option value="slow">缓速</option></select></label>}
                          {useMastery&&(masteryChoice==="push"||!masteryChoice&&catalog?.weapons[weapon]?.mastery==="push")&&<label>推离距离<select aria-label="推离距离" value={pushDistance} onChange={e=>setPushDistance(e.target.value)}><option value="ft10">最多10尺</option><option value="ft5">最多5尺</option><option value="none">不推离</option></select></label>}
                          {attackKind==="light_extra"&&<p>每回合一次，需使用另一把轻型武器；已掌握迅击时可不消耗附赠动作。</p>}
                          </>
                        )}
                        {mode === "cast" && (
                          <div className="form-row">
                            <label>
                              已准备法术
                              <select
                                value={spell}
                                onChange={(e) => setSpell(e.target.value)}
                              >
                                <option value="">选择法术</option>
                                {current?.dnd.prepared
                                  .filter((id: string) => supportedSpell(id))
                                  .map((id: string) => {
                                    const entry = catalog?.spells.find((item: any) => item.id === id);
                                    return <option key={id} value={id}>
                                      {spellName(id, entry?.name_zh || entry?.name)}
                                      {" · " + spellActionCost(entry)}
                                    </option>;
                                  })}
                              </select>
                            </label>
                            <label>
                              消耗环阶
                              <select
                                value={slot}
                                onChange={(e) => setSlot(+e.target.value)}
                              >
                                <option value={0}>
                                  {spellLevel
                                    ? `自动使用${spellLevel}环（剩余 ${current?.dnd.slots?.[String(spellLevel)]?.remaining || 0}）`
                                    : "戏法，不消耗法术位"}
                                </option>
                                {Object.entries(current?.dnd.slots || {}).map(
                                  ([lv, s]: [string, any]) => (
                                    <option
                                      key={lv}
                                      value={lv}
                                      disabled={
                                        !s.remaining ||
                                        +lv < spellLevel
                                      }
                                    >
                                      {lv} 环 · {s.remaining}/{s.max}
                                    </option>
                                  ),
                                )}
                              </select>
                            </label>
                          </div>
                        )}
                        {mode === "cast" && extraSpellParameters.filter((p:any)=>p.kind!=='allocation').map((p:any)=><label key={p.id}>{p.label}{['integer','number'].includes(p.kind)?<input type="number" step={p.kind==='number'?'any':1} aria-label={p.label} min={p.minimum} max={p.maximum} value={castValues[p.id]??p.default??p.minimum??1} onChange={e=>setCastValues({...castValues,[p.id]:e.target.value})}/>:<select aria-label={p.label} value={spellParameters[p.id] as string} onChange={e=>setCastValues({...castValues,[p.id]:e.target.value})}>{(p.options||[]).map((value:string)=><option key={value} value={value}>{catalog?.conditions?.[value]||catalog?.skills?.[value]?.[1]||value}</option>)}</select>}</label>)}
                        {mode === "cast" && extraSpellParameters.filter((p:any)=>p.kind==='allocation'&&eligibleSpellTargets.length>1).map((p:any)=><SpellAllocation key={p.id} parameter={p} targets={all.filter(t=>eligibleSpellTargets.includes(t.id))} total={preview?.allocation_counts?.[p.id]||0} values={spellAllocations} onChange={setSpellAllocations}/>)}
                        {mode === "cast" && multipleSpell && <fieldset><legend>选择法术目标（{eligibleSpellTargets.length}/{preview?.maximum_targets||1}）</legend>{all.filter(unit=>(preview?.targets||[]).includes(unit.id)).map(unit=><label key={unit.id}><input type="checkbox" aria-label={`选择法术目标${unit.name}`} checked={eligibleSpellTargets.includes(unit.id)} onChange={e=>setSpellTargets(e.target.checked?[...spellTargets,unit.id]:spellTargets.filter(id=>id!==unit.id))}/>{unit.name} · {unit.hp}/{unit.max_hp} HP</label>)}<button disabled={!canAct||pending||previewBusy||invalidSpellAllocation||!eligibleSpellTargets.length||eligibleSpellTargets.length>(preview?.maximum_targets||1)} onClick={()=>run(()=>command({op:'cast',spell,slot_level:slot,targets:eligibleSpellTargets,parameters:spellParameters}))}>确认对所选目标施法</button></fieldset>}
                        {mode === "cast" && spell && (
                          <p className="muted">施放{spellName(spell, selectedSpell?.name_zh || selectedSpell?.name)}消耗：{spellActionCost(selectedSpell)}</p>
                        )}
                        {mode === "rescue" && (
                          <p className="rescue-note">
                            急救稳定后队友仍昏迷。若准备了疗伤术或治疗真言，可改用治疗法术恢复HP。
                            {current?.dnd.prepared
                              .filter((id: string) =>
                                ["cure-wounds", "healing-word"].includes(id),
                              )
                              .map((id: string) => (
                                <button
                                  key={id}
                                  onClick={() => {
                                    setMode("cast");
                                    setSpell(id);
                                    setSlot(0);
                                  }}
                                >
                                  改用{spellName(id)}
                                </button>
                              ))}
                          </p>
                        )}
                        {mode==="cast" && ["fireball","burning-hands"].includes(spell) && current?.dnd.subclass==="evoker" && current.dnd.level>=6 && <fieldset><legend>塑形法术 · 保护目标（最多{1+slot}名，须在本次效应范围内且可见）</legend>{(room.characters||[]).filter((u:Unit)=>u.id!==current.id).map((u:Unit)=><label key={u.id}><input type="checkbox" checked={sculptTargets.includes(u.id)} onChange={e=>setSculptTargets(e.target.checked?[...sculptTargets,u.id]:sculptTargets.filter(id=>id!==u.id))}/>{u.name}</label>)}</fieldset>}
                        {current?.dnd.arcane_ward&&<p>奥术守御 {current.dnd.arcane_ward.hp}/{current.dnd.arcane_ward.max_hp} HP</p>}
                        {room.is_host&&<PsionicObjects disabled={pending||room.busy||room.paused} onRegister={values=>run(()=>command({op:"register_psionic_object",...values}))}/>}
                        <FeatureActions
                          options={room.feature_options || []}
                          canAct={canAct}
                          pending={pending}
                          onUse={(feature, parameters) => run(() => command({op:"feature", feature,...parameters}))}
                        />
                        <div className="quick-actions">
                          <CommonActions options={(room.common_actions || [{id:"dash",name:"疾走",available:true,parameters:[]},{id:"dodge",name:"闪避",available:true,parameters:[]},{id:"disengage",name:"撤离",available:true,parameters:[]}]).filter((o:any)=>o.id!=="attack")} disabled={!canAct||pending} onUse={(action,values)=>run(()=>command({op:"action",action,...values}))}/>
                          <button disabled={!canAct||pending||!current?.conditions?.includes("prone")} onClick={()=>run(()=>command({op:"action",action:"stand"}))}>起立</button>
                          <button
                            className="primary end-turn"
                            disabled={!canAct || pending}
                            onClick={() =>
                              run(() => command({ op: "end_turn" }))
                            }
                          >
                            <SkipForward size={16} />
                            结束我的回合
                          </button>
                        </div>
                      </>
                    )}
                  </section>
                )}
                {room.error && (
                  <section className="panel failure">
                    <p>{room.error}</p>
                    {room.is_host && (
                      <button
                        className="primary"
                        disabled={room.busy || pending}
                        onClick={() =>
                          run(() =>
                            api("/rooms/" + room.id + "/battle/retry", {}),
                          )
                        }
                      >
                        <RotateCcw size={16} />
                        保留已执行动作并继续
                      </button>
                    )}
                  </section>
                )}
                <Party
                  units={room.characters}
                  mine={mine}
                  room={room}
                  run={run}
                  api={api}
                  message={message}
                />
                {mine && (
                  <div className="panel handoff">
                    <label>
                      离线托管交代
                      <textarea
                        rows={2}
                        value={handoff}
                        onChange={(e) => setHandoff(e.target.value)}
                      />
                    </label>
                    <button
                      onClick={() =>
                        run(() =>
                          api("/rooms/" + room.id + "/control/" + mine.id, {
                            mode: mine.mode === "ai" ? "human" : "ai",
                            version: mine.control_version,
                            handoff,
                            profile_id:
                              companion === "demo"
                                ? mine.profile_id
                                : companion,
                          }),
                        )
                      }
                    >
                      {mine.mode === "ai"
                        ? "接管我的角色"
                        : "将我的角色交给 AI"}
                    </button>
                  </div>
                )}
              </section>
              <aside className="journal">
                <div className="journal-title">
                  <Dices size={18} />
                  <h2>行动与骰点</h2>
                  <small>服务器结算</small>
                </div>
                <RollLog events={room.events} />
              </aside>
            </main>
          )}
        </>
      )}
    </div>
  );
}

function Party({ units, mine, room, run, api, message }: any) {
  return (
    <section className="panel party">
      <h3>
        <Users size={16} />
        队伍与邀请
      </h3>
      {units.map((c: Unit) => (
        <div className="party-row" key={c.id}>
          <span className="unit-avatar">{c.name[0]}</span>
          <strong>
            {c.name}
            <small>
              {c.owner === null
                ? "未分配 · AI"
                : c.id === mine?.id
                  ? "我的角色"
                  : c.mode === "ai"
                    ? "玩家角色 · AI 托管"
                    : "玩家角色"}
            </small>
          </strong>
          <span>
            {c.hp}/{c.max_hp} HP
            {c.hp <= 0 && (
              <small className="death-status">{deathStatus(c)}</small>
            )}
          </span>
          {room.is_host && c.owner === null && (
            <button
              onClick={() =>
                run(async () => {
                  const r = await api(
                    "/rooms/" + room.id + "/invites/" + c.id,
                    {},
                  );
                  message(
                    "邀请链接：" + location.origin + "/?invite=" + r.code,
                  );
                })
              }
            >
              邀请玩家
            </button>
          )}
        </div>
      ))}
    </section>
  );
}

export function spellActionCost(spell?: {casting_time?: string}) {
  if (!spell?.casting_time) return "施法时间待查询";
  if (spell.casting_time.startsWith("Bonus Action")) return "附赠动作";
  if (spell.casting_time.startsWith("Reaction")) return "反应";
  if (spell.casting_time.startsWith("Action")) return "动作";
  return spell.casting_time;
}

export function BattleMap({
  battle,
  units,
  current,
  selected,
  reachable,
  geometry,
  mode,
  canAct,
  onDoor,
  onCell,
  onUnit,
  onAim,
  preview,
  lastMove,
}: any) {
  const terrain = battle.map;
  const available = new Map(
    reachable.map((p: any) => [p.x + "," + p.y, p.cost]),
  );
  const colors = ["#332c24", "#483328", "#343b34", "#3c3545", "#3c3330"];
  const regionAt = (x: number, y: number) => terrain.regions.find((r:any)=>r.runs.some(([row,col,count]:number[])=>row===y && x>=col && x<col+count));
  const rangeCells = new Map(
    (preview?.range_cells || []).map((p: any) => [p.x + "," + p.y, p.band]),
  );
  const areaCells = new Set(
    (preview?.area_cells || []).map((p: any) => p.x + "," + p.y),
  );
  const threatCells = new Set(
    (preview?.threat_cells || []).map((p: any) => p.x + "," + p.y),
  );
  const lines = (terrain.obstacles || []).map((wall:any)=> <g key={wall.id} role={wall.kind === "door" ? "button" : "img"} tabIndex={wall.kind === "door" && canAct ? 0 : -1} aria-label={`${wall.name || wall.kind} · ${wall.kind === "door" ? (wall.is_open ? "关闭" : "打开")+"（消耗动作）" : "高度"+wall.height_ft+"英尺"}`} onClick={()=>wall.kind === "door" && canAct && onDoor?.(wall)} onKeyDown={e=>{if(wall.kind === "door" && canAct && (e.key === "Enter" || e.key === " ")){e.preventDefault();onDoor?.(wall)}}}>
    <title>{wall.name} · {wall.kind} · {wall.height_ft} ft{wall.locked ? " · 已锁定" : ""}</title>
    <line x1={wall.from.x*10} y1={wall.from.y*10} x2={wall.to.x*10} y2={wall.to.y*10} stroke="#100c09" strokeWidth={10} />
    <line x1={wall.from.x*10} y1={wall.from.y*10} x2={wall.to.x*10} y2={wall.to.y*10} stroke={wall.kind === "window" ? "#79c5d2" : wall.kind === "door" ? "#eaa34a" : "#a7a099"} strokeWidth={5} strokeDasharray={wall.is_open ? "3 9" : wall.kind === "window" ? "7 4" : undefined} />
  </g>);
  const sceneByCell = new Map<string, any>(
    (terrain.scene_entities || []).flatMap((entity: any) =>
      entity.cells.map((p: any) => [p.x + "," + p.y, entity]),
    ),
  );
  const unwalkable = new Set<string>(
    (terrain.blocked_ground || []).map((p: any) => p.x + "," + p.y),
  );
  return (
    <div className="map-scroll">
      <svg
        className="battle-map"
        viewBox={`-4 -4 ${hexExtent(terrain).width+8} ${hexExtent(terrain).height+8}`}
        role="group"
        aria-label="战斗地图"
      >
        {Array.from({ length: terrain.width * terrain.height }, (_, i) => {
          const x = i % terrain.width,
            y = Math.floor(i / terrain.width),
            r = regionAt(x, y);
          const key = x + "," + y;
          const allowed = available.has(key);
          const entity = sceneByCell.get(key);
          const p = { x, y };
          const entityLabel = entity ? `${entity.name} · 剩余 ${entity.rounds} 轮` : "";
          return (
            <g key={i}>
              <polygon points={hexPolygon({x,y})} fill={unwalkable.has(key) ? "#141821" : colors[terrain.regions.indexOf(r)%colors.length]} stroke="#ffffff18" />
              {entity && <polygon points={hexPolygon(p, 5)} fill={entity.kind === "barrier" || !entity.is_open ? "#b88e78" : "#bc9850"} opacity=".8" pointerEvents="none"><title>{entityLabel}</title></polygon>}
              {allowed && <polygon points={hexPolygon({x,y},3)} className="reachable" />}
              {rangeCells.has(x+","+y) && <polygon points={hexPolygon({x,y},2)} data-testid="range-cell" className={rangeCells.get(x+","+y)==="long" ? "range-long" : "range-normal"} pointerEvents="none" />}
              {mode === "move" && threatCells.has(x+","+y) && <polygon points={hexPolygon({x,y},4)} className="threat-cell" pointerEvents="none" />}
              {areaCells.has(x+","+y) && <polygon points={hexPolygon({x,y},1)} data-testid="area-cell" className="area-cell" pointerEvents="none" />}
              <polygon points={hexPolygon({x,y})} role="button" tabIndex={canAct?0:-1} aria-label={`格 ${x},${y} · ${r.name} · 高度 ${r.elevation_ft} 英尺${entityLabel ? " · " + entityLabel : ""}${allowed ? " · 可达 "+available.get(x+","+y)+" 英尺" : ""}`} fill="transparent" className="cell" onPointerEnter={()=>onAim?.({x,y})} onFocus={()=>onAim?.({x,y})} onClick={()=>canAct && onCell({x,y})} onKeyDown={e=>{if(canAct && (e.key === "Enter" || e.key === " ")){e.preventDefault();onCell({x,y})}}} />
            </g>
          );
        })}
        {terrain.regions.map((r: any) => (
          <text
            key={r.id}
            className="region-label"
            x={hexCenter({x:r.runs[0][1],y:r.runs[0][0]}).x-16}
            y={hexCenter({x:r.runs[0][1],y:r.runs[0][0]}).y-10}
          >
            {r.name} · {r.elevation_ft > 0 ? "+" : ""}
            {r.elevation_ft} ft
          </text>
        ))}
        {(terrain.scene_entities || []).filter((obj: any) => obj.kind === "passage").map((obj: any) => {
          const p = hexCenter(obj.cells[0]);
          const label = `${obj.name} · ${obj.is_open ? "关闭" : "打开"}（消耗动作） · 剩余 ${obj.rounds} 轮`;
          return <g key={obj.id} role="button" tabIndex={canAct ? 0 : -1} aria-label={label}
            onClick={() => canAct && onDoor?.(obj)} onKeyDown={e => {
              if (canAct && (e.key === "Enter" || e.key === " ")) {
                e.preventDefault();
                onDoor?.(obj);
              }
            }}>
            <title>{label}</title>
            <rect x={p.x + 8} y={p.y - 14} width={12} height={12} rx={2} fill="#211606" stroke="#edc37e" />
          </g>;
        })}
        {lines}
        {lastMove?.path?.length > 0 && (
          <polyline
            className="last-move-path"
            points={[
              ...(lastMove.origin ? [lastMove.origin] : []),
              ...lastMove.path,
            ]
              .map(
                (p: Point) =>
                  `${hexCenter(p).x},${hexCenter(p).y}`,
              )
              .join(" ")}
            pointerEvents="none"
          />
        )}
        {preview?.path?.length > 0 && (
          <g className="route-preview" pointerEvents="none">
            <polyline
              points={preview.path
                .map(
                  (p: Point) =>
                    `${hexCenter(p).x},${hexCenter(p).y}`,
                )
                .join(" ")}
            />
            {preview.path.slice(1).map((p: Point, i: number) => (
              <circle
                key={i}
                cx={hexCenter(p).x}
                cy={hexCenter(p).y}
                r={3}
              />
            ))}
          </g>
        )}
        {(preview?.risks || []).map((risk: any, i: number) => (
          <g className="opportunity-warning" key={i} pointerEvents="none">
            <line
              x1={hexCenter(risk.at).x}
              y1={hexCenter(risk.at).y}
              x2={hexCenter(risk.leaving_to).x}
              y2={hexCenter(risk.leaving_to).y}
            />
            <text
              x={hexCenter(risk.at).x}
              y={hexCenter(risk.at).y-7}
              textAnchor="middle"
            >
              !
            </text>
          </g>
        ))}
        {units.map((c: Unit) => {
          const p = battle.positions[c.id];
          if (!p) return null;
          const g = geometry[c.id];
          return (
            <g
              key={c.id}
              role="button"
              tabIndex={0}
              aria-label={`${c.name}，${c.hp}/${c.max_hp}生命值${g ? "，距离" + Math.round(g.distance) + "英尺" + (g.visible ? "，可见" : "，被遮挡") : ""}`}
              transform={`translate(${hexCenter(p).x},${hexCenter(p).y})`}
              className={
                "map-unit " +
                ((c as any).summon?.team === "party" ? "ally" : c.dnd.npc ? "enemy" : "ally") +
                (current?.id === c.id ? " current" : "") +
                (selected === c.id ? " selected" : "") +
                (c.hp <= 0 ? " down" : "") +
                (preview?.targets?.includes(c.id) ? " targetable" : "") +
                (preview?.friendly_targets?.includes(c.id)
                  ? " friendly-fire"
                  : "")
              }
              onPointerEnter={() => onAim?.(p)}
              onFocus={() => onAim?.(p)}
              onClick={(e) => {
                e.stopPropagation();
                onUnit(c);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onUnit(c);
                }
              }}
            >
              <title>
                {c.name} · HP {c.hp}/{c.max_hp} · {g?.visible ? "可见" : "遮挡"}{" "}
                · {g?.distance.toFixed(1)} 英尺 · {deathStatus(c)}
              </title>
              <circle r={19} />
              <text textAnchor="middle" dy="5">
                {c.name[0]}
              </text>
              <rect
                className="hp-bg"
                x={-17}
                y={21}
                width={34}
                height={4}
                rx={2}
              />
              <rect
                className="hp-fill"
                x={-17}
                y={21}
                width={(34 * c.hp) / c.max_hp}
                height={4}
                rx={2}
              />
              {current?.id === c.id && <circle className="turn-ring" r={23} />}
              {c.hp <= 0 && (
                <g className="down-marker">
                  <circle cx={14} cy={-14} r={8} />
                  <text x={14} y={-11} textAnchor="middle">
                    {c.dnd.npc
                      ? "败"
                      : c.dnd.death?.dead
                        ? "亡"
                        : c.dnd.death?.stable
                          ? "稳"
                          : "危"}
                  </text>
                </g>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function SpellSlots({ unit }: { unit?: Unit }) {
  const slots = unit?.dnd.slots || {};
  if (!Object.keys(slots).length) return null;
  return (
    <section className="spell-slots" aria-label="法术位剩余情况">
      <strong>
        {unit?.dnd.class_id === "warlock" ? "契约法术位" : "法术位"}
      </strong>
      {Object.entries(slots).map(([level, value]: [string, any]) => (
        <div key={level} className={value.remaining ? "" : "empty"}>
          <span>{level} 环</span>
          <span className="slot-pips" aria-hidden="true">
            {Array.from({ length: value.max }, (_, i) => (
              <i key={i} className={i < value.remaining ? "filled" : ""} />
            ))}
          </span>
          <b>
            {value.remaining}/{value.max}
          </b>
        </div>
      ))}
    </section>
  );
}

export function RollLog({ events }: any) {
  return (
    <div className="roll-log">
      {[...events]
        .reverse()
        .filter((e: any) =>
          [
            "rules",
            "battle_end",
            "reaction_request",
            "error",
            "narration",
          ].includes(e.kind),
        )
        .slice(0, 80)
        .map((e: any) => (
          <article key={e.seq} className={"log-card " + e.kind}>
            <div className="log-meta">
              <span>{e.actor}</span>
              <small>
                #{e.seq} ·{" "}
                {new Date(e.at).toLocaleTimeString("zh-CN", {
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </small>
            </div>
            <p>{ruleText(e)}</p>
            {e.operation === "action" && e.result?.check && <div className="hit">检定 d20：{e.result.check.rolls?.flat().join(" / ")} · 修正 {e.result.check.bonus} · 结果 {e.result.check.total} / DC {e.result.check.dc} · {e.result.check.success?"成功":"失败"}</div>}
            {e.operation === "action" && e.result?.automatic && <div className="effect">无需掷骰 · {e.result.success?"成功":"未能达成"}</div>}
            {e.operation === "stabilize" && e.result?.check && (
              <div className="hit">
                急救医药检定 {e.result.check.total} / DC 10 ·{" "}
                {e.result.stable ? "稳定，仍为0 HP" : "未稳定"}
              </div>
            )}
            {e.operation === "death_save" && (
              <div className="death-status">
                濒死豁免 d20：{e.result?.natural} ·{" "}
                {e.result?.hp > 0
                  ? "恢复1 HP"
                  : e.result?.death?.dead
                    ? "死亡"
                    : e.result?.death?.stable
                      ? "已稳定"
                      : `成功 ${e.result?.death?.successes || 0}/3 · 失败 ${e.result?.death?.failures || 0}/3`}
              </div>
            )}
            {e.result?.attack && (
              <div className={"hit " + (e.result.hit ? "yes" : "no")}>
                攻击 {e.result.attack.rolls?.flat().join(" / ")} · 修正{" "}
                {e.result.attack.bonus} · 结果 <b>{e.result.attack.total}</b> /
                AC {e.result.attack.dc} ·{" "}
                {e.result.hit
                  ? e.result.critical
                    ? "重击"
                    : "命中"
                  : "未命中"}
              </div>
            )}
            {e.result?.healed !== undefined && <div className="effect">恢复 {e.result.healed} HP · HP {e.result.hp_before} → {e.result.hp_after}</div>}
            {e.result?.damage && (
              <div className="damage">
                伤害 {e.result.damage.incoming} → 实际 {e.result.damage.applied}{" "}
                · HP {e.result.damage.hp_before} → {e.result.damage.hp_after}
              </div>
            )}
            {e.result?.effects?.map((effect: any, i: number) => (
              <div className="effect" key={i}>
                {effect.save && (
                  <span>
                    目标豁免{" "}
                    {effect.save.automatic
                      ? "自动失败"
                      : `${effect.save.total} / DC ${effect.save.dc}`}{" "}
                    · {effect.save.success ? "成功" : "失败"}
                  </span>
                )}
                {effect.attack && (
                  <span>
                    法术攻击 {effect.attack.total} / AC {effect.attack.dc} ·{" "}
                    {effect.hit ? "命中" : "未命中"}
                  </span>
                )}
                {effect.damage && (
                  <span>
                    伤害 {effect.damage.incoming} → {effect.damage.applied}
                  </span>
                )}
                {effect.healed !== undefined && (
                  <span>恢复 {effect.healed} HP</span>
                )}
              </div>
            ))}
            {e.result?.rolls?.length > 0 && (
              <div className="dice-detail">
                {e.result.rolls.map((r: any, i: number) => (
                  <div key={i}>
                    <Dices size={13} />
                    <code>{r.notation}</code>
                    <span>
                      [{r.rolls.map((g: number[]) => g.join(", ")).join(" / ")}]
                      {r.modifier
                        ? ` ${r.modifier > 0 ? "+" : ""}${r.modifier}`
                        : ""}
                    </span>
                    {r.minimum_face>0&&<small>原骰 [{r.raw_rolls?.flat().join(", ")}] · 每骰最低 {r.minimum_face}</small>}
                    <b>{r.total}</b>
                  </div>
                ))}
              </div>
            )}
          </article>
        ))}
    </div>
  );
}



export function BattleEndConditions({battle, units}: {battle: any; units: Unit[]}) {
  if (!battle?.end_conditions?.length) return null;
  const names = Object.fromEntries(units.map(c => [c.id, c.name]));
  const outcomes: Record<string, string> = {victory: '我方胜利', defeat: '我方失败', ended: '结束交战'};
  return <section className="battle-objectives" aria-label="特殊战斗结束条件">
    <h3>特殊结束条件 <small>任一条触发即结束</small></h3>
    <ul>{battle.end_conditions.map((rule: any) => <li key={rule.id} className={battle.end_reason?.condition?.id === rule.id ? 'triggered' : ''}>
      <strong>{rule.description}</strong><span> → {outcomes[rule.outcome]}</span>
      <small>{rule.trigger === 'rounds_completed'
        ? `完整经过 ${rule.rounds} 轮（已完成 ${Math.max(0, battle.round - 1)} 轮）`
        : `${rule.actors.map((id: string) => names[id] || id).join('、')} · ${rule.match === 'any' ? '任意一个' : '全部'}${rule.trigger === 'dead' ? '实际死亡' : ` HP ≤ ${rule.hp}`}`}</small>
      {battle.end_reason?.condition?.id === rule.id && <b>已触发</b>}
    </li>)}</ul>
    {battle.active && <p>未触发时，仍保留常规失能与濒死救援结算。</p>}
  </section>;
}
