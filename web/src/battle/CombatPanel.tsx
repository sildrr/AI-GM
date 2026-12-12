import { useEffect, useId, useMemo, useRef, useState, type ComponentType } from "react";
import {
  ArrowLeft, ArrowUpFromLine, Biohazard, Brain, Check, Crosshair, Dices, Droplet, EyeOff, Flame,
  FlaskConical, Footprints, Hand, HandHelping, HeartPulse, Package, ScrollText, Search, Shield,
  ShieldHalf, SkipForward, Skull, Snowflake, Sparkles, Star, Sun, Sword, Swords, Undo2, WandSparkles,
  Waves, Wind, X, Zap,
} from "lucide-react";
import { center } from "./hex";
import { raisedBoard, points, type RaisedMap } from "./raised-board";
import stoneTexture from "./assets/cave-stone.webp";
import cliffTexture from "./assets/cave-cliff.webp";
import campfireSprite from "./assets/campfire.webp";
import { miniature, type PartyMember } from "./miniatures";
import { BattleMapViewport } from "./BattleMapViewport";
import { buildFx, type FxBatch } from "./fx";
import { Pips, ResourceGrid, SlotTrack, type Recovery } from "../resources";
import { Portrait, companionName } from "../ui";
import "./combat-panel.css";

type Point = { x:number; y:number };
type LightLevel = "bright"|"dim"|"dark";
const LIGHT_LABEL:Record<LightLevel,string> = {bright:"明亮", dim:"微光", dark:"黑暗"};
type Unit = {
  id:string; name:string; hp:number; max_hp:number; temp_hp:number; side:string;
  position:Point; altitude:number; visible:boolean; allied:boolean; controlled:boolean;
  initiative:number; stable:boolean; dead:boolean; banished:boolean; prone:boolean; distance:number;
  companion_id?:string;
  human?:boolean;
};
type ObjectView = {id:string; name:string; position:Point; cells:Point[]; condition:string; carried_by?:string; map_obstacle:boolean; display_kind?:string; interactions:string[];interaction_labels?:Record<string,string>};
type Route = {destination:Point; path:Point[]; cost:number; opportunity:string[]};
type WeaponUse = {use:string; two_handed:boolean; reach:number; normal_reach?:number; targets:string[]};
type Weapon = {id:string; name:string; mode:string; reach:number; normal_reach?:number; targets:string[]; variants?:WeaponUse[]};
type Cost = "action"|"bonus"|"reaction"|"long"|"move"|"free";
type Action = {
  id:string; name:string; form:"attack"|"move"|"movement"|"utility"|"cast"|"ability"; rank:number|null; slots:number[];
  options:string[]; items?:{id:string;name:string;quantity:number}[]; feat_payments?:string[]; range?:string; sculpt:boolean; haste:boolean;
  aim?:"area"|"self"|"creature"; cost?:Cost; elements?:string[]; heals?:boolean;
  area_preview?:boolean; area_points_limit?:number;
};
type RuleEvent = {kind:string; revision:number; actor_id?:string; [key:string]:unknown};
type Snapshot = {
  encounter_id:string; revision:number; active:boolean; paused:boolean; busy:boolean; error:string;
  phase:string; round:number; current_id:string; focus_id:string; control_source:string;
  can_act:boolean; host_takeover?:boolean; can_fly?:boolean; metamagic?:string[]; driver:"human"|"companion"|"dm"; outcome_label?:string;
  map:RaisedMap & {light_sources?:{position:Point; bright_ft:number; dim_ft:number}[]};
  lighting?:LightLevel[][];
  order:string[]; units:Unit[]; objects:ObjectView[]; zones:{id:string;label:string;cells:Point[];center?:Point}[];
  actions:Action[]; weapons:Weapon[]; reachable:Route[]; events:RuleEvent[];
  end_conditions:{id:string;description:string}[];
  spell_slots:Record<string, number>; spell_slot_max?:Record<string, number>; slot_recovery?:"short"|"long";
  resources:Record<string,{name:string;remaining:number;maximum?:number|null;recovery?:Recovery}>;
  budget:{movement:number;actions:number;bonus_actions:number;reactions:number;extra_attacks:number};
  decisions:{id:string;owner_id:string;label:string;target_ids:string[];subject_id?:string;purpose?:string;option?:string;description?:string;target_labels?:Record<string,string>;rule_id:string}|null;
};

const OPTIONS:Record<string,string> = {
  heal:"治疗", sear:"灼烧", open:"打开", close:"关闭", interpose:"护身掌", fist:"金刚拳",
  push:"飞击掌", grapple:"擒拿掌", crush:"挤压", asleep:"沉睡", panicked:"恐慌", sickened:"病弱",
  avenger:"复仇圣灵", defender:"守护圣灵", demon:"恶魔", devil:"魔鬼", yugoloth:"尤格罗斯魔",
  air:"气", earth:"土", fire:"火", water:"水", land:"陆地", warm:"温暖", chill:"冻寒",
  impact:"立即引爆", hold:"保留冰球", left:"左侧", right:"右侧", inside:"内侧", outside:"外侧",
  line:"直线", globe:"球形", "line:left":"直线，向左推", "line:right":"直线，向右推",
  "dome:inside":"半球，向内推", "dome:outside":"半球，向外推",
  fuming:"愤怒妖精", mirthful:"欢愉妖精", tricksy:"戏法妖精",
  beholderkin:"眼魔族裔", slaad:"史拉蟾", "star-spawn":"星之孳生者",
  ghostly:"幽魂", putrid:"腐尸", skeletal:"骸骨",
  fissures:"裂隙", structures:"结构", both:"裂隙与结构",
  charmed:"魅惑", petrified:"石化", curse:"诅咒", "max-hp":"生命值上限", befuddlement:"摧心",
};
const META:Record<string,string> = {
  careful:"谨慎", distant:"远程", empowered:"强效", extended:"延时", heightened:"升阶",
  quickened:"瞬发", seeking:"追踪", subtle:"隐秘", transmuted:"转化", twinned:"孪生",
};
const ALLOCATIONS = new Set(["spell.mass-heal","spell.power-word-fortify"]);
const SKILLS:Record<string,string> = {
  stealth:"隐匿", perception:"察觉", investigation:"调查", athletics:"运动", acrobatics:"体操",
  intimidation:"威吓", persuasion:"说服", deception:"欺瞒", performance:"表演",
};
const DAMAGE:Record<string,string> = {
  slashing:"挥砍", piercing:"穿刺", bludgeoning:"钝击", force:"力场", fire:"火焰", cold:"寒冷",
  necrotic:"暗蚀", radiant:"光耀", psychic:"心灵", lightning:"闪电", acid:"强酸", thunder:"雷鸣", poison:"毒素",
};
const PURPOSES:Record<string,string> = {attack:"攻击掷骰", damage:"伤害掷骰", healing:"治疗掷骰", initiative:"先攻", concentration:"专注", "death-save":"濒死豁免"};
/** Actions that need no target at all. */
const quick = new Set(["core.dash","core.dodge","core.disengage","core.stand","core.hide","core.search_hidden"]);
const pointKey = (point?:Point) => point ? `${point.x},${point.y}` : "";
/** Two-character token labels; when names share a prefix, use their distinguishing ends. */
function tokenLabels(units:Unit[]) {
  const count = new Map<string,number>();
  for (const u of units) count.set(u.name.slice(0,2), (count.get(u.name.slice(0,2)) ?? 0) + 1);
  return new Map(units.map(u=>[u.id, (count.get(u.name.slice(0,2)) ?? 0) > 1 && u.name.length > 2 ? u.name.slice(-2) : u.name.slice(0,2)]));
}

type Icon = ComponentType<{size?:number}>;
const ACTION_ICONS:Record<string,Icon> = {
  "core.move":Footprints, "core.dash":Wind, "core.disengage":Undo2, "core.dodge":ShieldHalf, "core.help":HandHelping,
  "core.hide":EyeOff, "core.search":Search, "core.search_hidden":Search, "core.stand":ArrowUpFromLine,
  "core.attack":Swords, "core.light_attack":Sword, "core.utilize":Hand, "item.draw-weapon":Sword,
  "item.stow-weapon":Package, "item.drink-healing":FlaskConical, "item.cast-scroll":ScrollText,
};
const ELEMENT_ICONS:Record<string,Icon> = {
  fire:Flame, cold:Snowflake, lightning:Zap, thunder:Waves, radiant:Sun, necrotic:Skull,
  force:Sparkles, psychic:Brain, acid:Droplet, poison:Biohazard,
};
function iconFor(action:Action):Icon {
  if (ACTION_ICONS[action.id]) return ACTION_ICONS[action.id];
  if (action.id.startsWith("item.")) return Package;
  if (action.form==="cast") return action.heals ? HeartPulse : ELEMENT_ICONS[action.elements?.[0] ?? ""] ?? WandSparkles;
  if (action.form==="attack") return Swords;
  if (action.form==="move"||action.form==="movement") return Wind;
  if (action.form==="utility") return Hand;
  return Star;
}
const COST_LABEL:Record<Cost,string> = {action:"动作", bonus:"附赠动作", reaction:"反应", long:"长施法", move:"移动", free:"自由"};
function costOf(action:Action):Cost|undefined {
  if (action.cost) return action.cost;
  if (action.id==="core.stand"||action.form==="move") return "move";
  if (action.id==="core.light_attack") return "bonus";
  if (action.id.startsWith("item.draw")||action.id.startsWith("item.stow")) return "free";
  if (action.form==="attack"||action.form==="utility"||action.form==="movement") return "action";
  return undefined;
}
const GROUPS:[string,Icon,(a:Action)=>boolean][] = [
  ["移动", Footprints, a=>a.form==="move"||a.form==="movement"],
  ["攻击", Swords, a=>a.form==="attack"],
  ["法术", Flame, a=>a.form==="cast"&&!a.items?.length],
  ["动作", Hand, a=>(a.form==="utility"||a.form==="ability")&&!a.items?.length],
  ["物品", Package, a=>!!a.items?.length],
];
/** Range in feet as shown to the player: "120 feet" → 120, "Touch" → 5, "Self" → 0. */
function feet(range?:string) {
  if (!range) return 0;
  if (/touch/i.test(range)) return 5;
  return Number(range.match(/\d+/)?.[0] || 0);
}
function rangeLabel(range?:string) {
  if (!range) return "";
  if (/touch/i.test(range)) return "触及";
  if (/^self/i.test(range)) return "自身";
  const n = feet(range);
  if (/^unlimited$/i.test(range)) return "无限";
  if (/^sight$/i.test(range)) return "视野内";
  if (/^special$/i.test(range)) return "特殊";
  return n ? `${n} 尺` : range;
}

function describe(event:RuleEvent, units:Map<string,Unit>, objects:Map<string,ObjectView>) {
  const who = (id:unknown) => units.get(String(id))?.name || objects.get(String(id))?.name || "";
  const actor = who(event.actor_id), target = who(event.target);
  const ofActor = actor ? `${actor} · ` : "";
  switch(event.kind) {
    case "turn_started": return `第 ${event.round} 轮 · ${actor || "单位"} 的回合`;
    case "action_used":
    case "reaction_used": {
      const targetIds = Array.isArray(event.targets) ? event.targets : [];
      const names = [...new Set(targetIds.map(who).filter(Boolean))].join("、");
      const round = typeof event.round === "number" ? `第 ${event.round} 轮 · ` : "";
      return `${round}${ofActor}${event.kind==="reaction_used" ? "回应 · " : ""}${event.action_name || "使用战斗行动"}${names ? " → " + names : ""}`;
    }
    case "roll": {
      const purpose = String(event.purpose);
      const name = PURPOSES[purpose] ?? (purpose.startsWith("save:") ? "豁免掷骰" : purpose.startsWith("check:") ? "检定掷骰" : purpose.includes("damage") ? "伤害掷骰" : "掷骰");
      return `${ofActor}${name} d${event.sides} → ${event.value}`;
    }
    case "final_hit": return `${ofActor}${event.critical ? "重击" : "命中"}${target ? " " + target : ""} · 攻击 ${event.total}`;
    case "final_miss": return `${ofActor}未命中${target ? " " + target : ""} · 攻击 ${event.total}`;
    case "damage": return `${target || actor} 受到 ${event.amount} 点${DAMAGE[String(event.damage_type)] || ""}伤害`;
    case "object_damage": return `${target || "物件"} 受到 ${event.amount} 点伤害`;
    case "heal": return `${target} 回复 ${event.amount} HP`;
    case "save": return `${target} · 豁免${event.success ? "成功" : "失败"}${event.total === undefined ? "" : ` ${event.total} / DC ${event.dc}`}`;
    case "check": return `${target} · ${SKILLS[String(event.skill)] || "检定"}${event.success ? "成功" : "失败"} ${event.total} / DC ${event.dc}`;
    case "initiative": return `${target} · 先攻 ${event.total}${event.surprised ? " · 受突袭" : ""}`;
    case "stabilized": return `${target} 已稳定`;
    case "concentration_ended": return `${who(event.caster)} 的专注结束`;
    case "object_interaction": return `${ofActor}${event.interaction_name || OPTIONS[String(event.interaction)] || "操作物件"} ${target}`;
    case "teleport": return `${target || actor} 传送`;
    case "summon": return `${ofActor}召唤 ${target}`;
    case "banished": return `${target} 离开战场`;
    case "retreated": return `${actor} 撤离战场`;
    case "death": return `${target} 已死亡`;
    default: return "";
  }
}
const LOG_TONE:Record<string,string> = {turn_started:"turn", action_used:"action", reaction_used:"action", final_hit:"hit", final_miss:"miss", damage:"damage", object_damage:"damage", heal:"heal", death:"damage", save:"save", check:"save"};

async function request<T>(path:string, body?:unknown, signal?:AbortSignal):Promise<T> {
  const response = await fetch(path, body === undefined ? {signal} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body), signal,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "战斗指令参数无效");
  return data;
}

type AimMode = "unit"|"point"|"secondary"|"area";

export function CombatPanel({roomId, roomRevision, isHost, onChange, onReturn, title, party = []}:{
  roomId:string; roomRevision:number; isHost:boolean; onChange:()=>void; onReturn:()=>void; title?:string; party?:PartyMember[];
}) {
  const root = `/api/rooms/${roomId}`;
  const [state,setState] = useState<Snapshot>();
  const map=state?.map;
  const cave=[title,...(map?.regions ?? []).map(r=>r.name),...(map?.obstacles ?? []).map(w=>w.name)]
    .some(name=>name && /洞穴|洞窟|洞室|岩洞|矿洞|矿坑|石窟|地穴|岩台|石崖|cave|cavern/i.test(name));
  const pieces=new Map(state?.units.map(unit=>[unit.id,miniature(unit,party)]));
  const [rotation,setRotation] = useState(0);
  const board=useMemo(()=>map ? raisedBoard(map,cave,rotation) : undefined,[map,cave,rotation]);
  const [showGrid,setShowGrid] = useState(true);
  const [cutWalls,setCutWalls] = useState(true);
  const paintId = useId().replace(/:/g,"");
  const [error,setError] = useState("");
  const [submitting,setSubmitting] = useState(false);
  const [actionId,setActionId] = useState("");
  const [weaponId,setWeaponId] = useState("");
  const [weaponVariant,setWeaponVariant] = useState(0);
  const [itemId,setItemId] = useState("");
  const [targets,setTargets] = useState<string[]>([]);
  const [objectId,setObjectId] = useState("");
  const [interaction,setInteraction] = useState("");
  const [secondTarget,setSecondTarget] = useState("");
  const [ground,setGround] = useState<Point>();
  const [hover,setHover] = useState<Point>();
  const [secondPoint,setSecondPoint] = useState<Point>();
  const [area,setArea] = useState<Point[]>([]);
  const [areaPreview,setAreaPreview] = useState<{key:string;cells:Point[];error?:string}>();
  const [aim,setAim] = useState<AimMode>("unit");
  const [slot,setSlot] = useState<number>();
  const [option,setOption] = useState("");
  const [skill,setSkill] = useState("");
  const [protectedIds,setProtectedIds] = useState<string[]>([]);
  const [mastery,setMastery] = useState(false);
  const [override,setOverride] = useState("");
  const [pushDistance,setPushDistance] = useState(10);
  const [useHaste,setUseHaste] = useState(false);
  const [quickened,setQuickened] = useState(false);
  const [payment,setPayment] = useState("");
  const [diceCount,setDiceCount] = useState("");
  const [altitude,setAltitude] = useState("");
  const [extra,setExtra] = useState("");
  const [allocations,setAllocations] = useState<Record<string,string>>({});
  const [meta,setMeta] = useState("");
  const [fromType,setFromType] = useState("");
  const [toType,setToType] = useState("");
  const [altRoutes,setAltRoutes] = useState<{revision:number; altitude:number; reachable:Route[]}>();
  const [altLoading,setAltLoading] = useState(false);
  const [choice,setChoice] = useState("");
  const [radiant,setRadiant] = useState(false);
  const [lunarBonus,setLunarBonus] = useState(true);
  const [fx,setFx] = useState<FxBatch & {id:number}>();
  const requestSequence = useRef(0);
  const lastMap = useRef<{fingerprint:string;map:Snapshot["map"]} | undefined>(undefined);
  const busy = useRef(false);
  const seenRevision = useRef<number | undefined>(undefined);
  const fxTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const turnMovement = useRef<{id:string; max:number} | undefined>(undefined);

  async function refresh(signal?:AbortSignal) {
    const latest = ++requestSequence.current;
    const data = await request<Snapshot>(root+"/combat-v2", undefined, signal);
    if (latest !== requestSequence.current) return;
    const fingerprint=JSON.stringify(data.map);
    if (lastMap.current?.fingerprint === fingerprint) data.map=lastMap.current.map;
    else lastMap.current={fingerprint,map:data.map};
    setState(data);
  }
  useEffect(() => {
    const abort = new AbortController();
    refresh(abort.signal).catch(e => { if (!abort.signal.aborted) setError(e.message); });
    return () => abort.abort();
  }, [roomId,roomRevision]);
  useEffect(() => {
    setChoice(""); setRadiant(false); setLunarBonus(true);
  },[state?.decisions?.id]);

  // Replay newly resolved events as map animations (never on first load).
  useEffect(() => {
    if (!state) return;
    const seen = seenRevision.current;
    seenRevision.current = state.revision;
    if (seen === undefined || state.revision <= seen) return;
    const fresh = state.events.filter(e => e.revision > seen && !["turn_started","action_used","reaction_used"].includes(e.kind));
    if (!fresh.length) return;
    const batch = buildFx(fresh, new Map(state.units.map(u => [u.id, u.position])));
    if (!batch.items.length && !Object.keys(batch.tokens).length) return;
    const id = state.revision;
    setFx({...batch, id});
    clearTimeout(fxTimer.current);
    fxTimer.current = setTimeout(() => setFx(current => current?.id === id ? undefined : current), batch.duration);
  },[state?.revision]);
  useEffect(() => () => clearTimeout(fxTimer.current), []);

  function reset(action:Action|undefined) {
    setActionId(action?.id || ""); setTargets([]); setObjectId(""); setInteraction(""); setSecondTarget("");
    setGround(undefined); setSecondPoint(undefined); setArea([]); setHover(undefined);
    setAim(action?.area_points_limit ? "area" : action?.aim === "area" ? "point" : "unit");
    setSlot(action?.slots[0]); setOption(""); setSkill(""); setProtectedIds([]);
    setMastery(false); setOverride(""); setPushDistance(10); setUseHaste(false); setQuickened(false);
    setPayment(""); setDiceCount(""); setAltitude(""); setExtra(""); setAllocations({});
    setMeta(""); setFromType(""); setToType(""); setAltRoutes(undefined);
  }
  const lastActor = useRef("");
  useEffect(() => {
    if (!state) return;
    const newTurn = lastActor.current !== state.current_id;
    lastActor.current = state.current_id;
    if (newTurn || !state.actions.some(a=>a.id===actionId)) reset(state.actions.find(a=>a.form==="move") || state.actions[0]);
    if (newTurn || !state.weapons.some(w=>w.id===weaponId)) setWeaponId(state.weapons[0]?.id || "");
  },[state?.revision,state?.can_act,state?.current_id]);

  useEffect(() => {
    setAltRoutes(undefined);
    if (!state?.can_act || !state.can_fly || actionId !== "core.move" || altitude === "") {
      setAltLoading(false);
      return;
    }
    const height = Number(altitude);
    if (!Number.isInteger(height) || height < 0 || height > 300) {
      setAltLoading(false);
      return;
    }
    const abort = new AbortController();
    setAltLoading(true);
    request<{revision:number;reachable:Route[]}>(root+"/combat-v2/routes?altitude="+height, undefined, abort.signal)
      .then(data=>{ if (!abort.signal.aborted) setAltRoutes({...data,altitude:height}); })
      .catch(e=>{ if(!abort.signal.aborted) setError(e.message); })
      .finally(()=>{ if(!abort.signal.aborted) setAltLoading(false); });
    return ()=>abort.abort();
  },[roomId,state?.revision,state?.can_act,state?.can_fly,actionId,altitude]);

  const selectedAction = state?.actions.find(action=>action.id===actionId);
  const previewRequest = state?.can_act && !state.decisions && !submitting && selectedAction?.area_preview
    && (ground || area.length || selectedAction.aim==="self")
    ? JSON.stringify({
        encounter_id:state.encounter_id,
        revision:state.revision,
        op:"act",
        intent:{
          action_id:actionId, slot:slot ?? 0, point:ground, area_points:area,
          companion_point:secondPoint, option:option || undefined,
          payment:payment || undefined, altitude:altitude ? Number(altitude) : undefined,
          dice_count:diceCount ? Number(diceCount) : undefined,
          metamagic:meta==="distant" ? [{id:meta}] : undefined,
        },
      })
    : "";

  useEffect(() => {
    if (!previewRequest) return;
    const abort = new AbortController();
    request<{cells:Point[]}>(root+"/combat-v2/area-preview", JSON.parse(previewRequest), abort.signal)
      .then(result=>{
        if (!abort.signal.aborted) setAreaPreview({key:previewRequest,cells:result.cells});
      })
      .catch(error=>{
        if (!abort.signal.aborted) setAreaPreview({key:previewRequest,cells:[],error:error.message});
      });
    return () => abort.abort();
  },[roomId,previewRequest]);

  async function send(body:object, path=root+"/combat-v2/command") {
    if (busy.current) return;
    busy.current=true;
    setError(""); setSubmitting(true);
    try {
      await request(path,body);
      await refresh();
      onChange();
    } catch (e) {
      setError(e instanceof Error?e.message:"战斗请求失败");
      await refresh().catch(()=>{});
    } finally {
      busy.current=false; setSubmitting(false);
    }
  }
  if (!state || !board) return <div className="combat-loading">{error || "正在读取战场…"}</div>;

  const units = new Map(state.units.map(unit=>[unit.id,unit]));
  const labels = tokenLabels(state.units);
  const objects = new Map(state.objects.map(object=>[object.id,object]));
  const actor = units.get(state.focus_id);
  const active = units.get(state.current_id);
  const decision = state.decisions;
  const action = selectedAction;
  const weapon = state.weapons.find(w=>w.id===weaponId);
  const selectedUse = weapon?.variants?.[weaponVariant] ?? weapon?.variants?.[0];
  const itemOptions = action?.items;
  const selectedItem = itemOptions?.find(item=>item.id===itemId) ?? itemOptions?.[0];
  const routes = action?.form==="move" && altitude !== ""
    ? altRoutes?.revision===state.revision && altRoutes.altitude===Number(altitude) ? altRoutes.reachable : []
    : state.reachable;
  const selectedRoute = routes.find(route=>pointKey(route.destination)===pointKey(ground));
  const hoverRoute = !selectedRoute ? routes.find(route=>pointKey(route.destination)===pointKey(hover)) : undefined;
  const ready = state.can_act && !submitting && !decision;
  const attackTargets = new Set(action?.form==="attack" ? (selectedUse?.targets ?? weapon?.targets ?? []) : []);
  const targetables = action?.form==="attack"
    ? state.units.filter(u=>attackTargets.has(u.id))
    : state.units.filter(u=>!u.banished && (u.visible || u.controlled));
  const contact = state.objects.filter(obj=>obj.interactions.length>0);
  const place = active?.position;
  const shownRoute = selectedRoute ?? hoverRoute;
  const routeCells = new Set(shownRoute?.path.map(pointKey));
  const possible = new Set(routes.map(row=>pointKey(row.destination)));
  const zoneCells = new Set(state.zones.flatMap(zone=>zone.cells.map(pointKey)));
  const groundGaps = new Set(state.map.blocked_ground?.map(pointKey));
  // Keep a full-size tactical board responsive when hundreds of cells are visible.
  const detailedFloor = state.map.width * state.map.height <= 400;
  const currentPreview = previewRequest && areaPreview?.key === previewRequest ? areaPreview : undefined;
  const previewCells = new Set(currentPreview?.cells.map(pointKey));
  const reactions = decision?.rule_id==="core.opportunity_attack";
  const allowed = !submitting && state.can_act && !!decision;
  const range = (action?.form === "attack" ? selectedUse?.reach ?? weapon?.reach : feet(action?.range)) ?? 0;
  const actorHeight = state.map.regions.find(region=>region.runs.some(([y,x,n])=>actor?.position.y===y && actor.position.x>=x && actor.position.x<x+n))?.elevation_ft ?? 0;
  const casting = action?.form==="cast"||action?.form==="ability";
  const needsTarget = !!action && !quick.has(action.id) && action.form!=="move" && action.form!=="movement" && action.id!=="core.utilize";
  const element = action?.heals ? "heal" : action?.elements?.[0] ?? "arcane";

  // Remember this turn's starting movement so the bar shows what has been used.
  if (actor && (!turnMovement.current || turnMovement.current.id !== `${state.current_id}:${state.round}`))
    turnMovement.current = {id:`${state.current_id}:${state.round}`, max:state.budget.movement};
  const movementMax = Math.max(turnMovement.current?.max ?? 0, state.budget.movement);

  const setOneOrToggle = (id:string) => setTargets(previous => action?.form==="attack" || action?.form==="utility"
    ? [id]
    : previous.includes(id) ? previous.filter(v=>v!==id) : [...previous,id]);
  function pickPoint(point:Point) {
    if (!ready || !action || action.form==="attack") return;
    if (action.form==="move") {
      if (!possible.has(pointKey(point))) return;
      if (pointKey(point)===pointKey(ground)) return submit(); // second click on the chosen cell moves
      setGround(point);
      return;
    }
    if (!casting && action.form!=="utility") return;
    if (aim==="secondary") setSecondPoint(point);
    else if (aim==="area") setArea(previous=>previous.some(p=>pointKey(p)===pointKey(point))
      ? previous.filter(p=>pointKey(p)!==pointKey(point)) : previous.length<(action.area_points_limit || 10) ? [...previous,point] : previous);
    else if (aim==="point") {
      setGround(point);
      if (action.area_preview) setTargets([]);
    }
  }
  function selectUnit(unit:Unit) {
    if (!ready || !action) return;
    if (action.form==="move") { pickPoint(unit.position); return; }
    if (casting && aim!=="unit") { pickPoint(unit.position); return; }
    if (!needsTarget || !targetables.some(u=>u.id===unit.id)) return;
    // Clicking the already chosen attack target again confirms the attack.
    if (action.form==="attack" && targets[0]===unit.id) { submit(); return; }
    setOneOrToggle(unit.id);
  }
  function pickObject(obj:ObjectView) {
    if (!ready || !action) return;
    if (action.id==="core.utilize") { setObjectId(obj.id); setInteraction(obj.interactions[0]||""); return; }
    if (casting && aim!=="unit") { pickPoint(obj.position); return; }
    if (action.form!=="move") setOneOrToggle(obj.id);
  }
  const session = {encounter_id:state.encounter_id, revision:state.revision};
  function submit() {
    if (!action || !ready) return;
    const intent:Record<string,unknown> = {action_id:action.id};
    if (action.form==="move" && selectedRoute) intent.path=selectedRoute.path;
    else if (action.form==="attack") {
      if (weaponId) intent.weapon_id=weaponId;
      if (selectedUse) {
        intent.weapon_use=selectedUse.use;
        intent.two_handed=selectedUse.two_handed;
      }
      if (targets[0]) intent.target_id=targets[0];
      if (mastery) intent.mastery=true;
      if (override) intent.mastery_override=override;
      if (mastery) intent.push_distance=pushDistance;
    } else if (action.id==="core.utilize") {
      intent.target_id=objectId; intent.interaction=interaction;
    } else if (targets.length) {
      if (action.form==="utility") intent.target_id=targets[0];
      else intent.targets=targets;
    }
    if (ground && action.form!=="move") intent.point=ground;
    if (secondPoint) intent.companion_point=secondPoint;
    if (area.length) intent.area_points=area;
    if (secondTarget) intent.secondary_target_id=secondTarget;
    if (slot !== undefined) intent.slot=slot;
    if (option) intent.option=option;
    if (skill) intent.skill=skill;
    if (protectedIds.length) intent.protected=protectedIds;
    if (useHaste) intent.use_haste=true;
    if (quickened) intent.quickened=true;
    if (meta) {
      const choice:Record<string,unknown> = {id:meta};
      if (meta==="transmuted") { choice.from_type=fromType || null; choice.to_type=toType || null; }
      if (meta==="careful") choice.targets=protectedIds;
      intent.metamagic=[choice];
      if (meta==="careful" && !action.sculpt) delete intent.protected;
    }
    if (action.id === "spell.magic-missile" && targets.length) {
      intent.targets=targets.flatMap(id=>Array.from({length:Math.max(0,Math.min(12,Number(allocations[id] || 1)))},()=>id));
    }
    if (ALLOCATIONS.has(action.id)) {
      intent.allocations=Object.fromEntries(targets.map(id=>[id,Number(allocations[id]||0)]));
    }
    if (payment) intent.payment=payment;
    if (selectedItem) intent.item_id=selectedItem.id;
    if (diceCount) intent.dice_count=Number(diceCount);
    if (altitude) intent.altitude=Number(altitude);
    if (extra.trim()) {
      try {
        const parsed = JSON.parse(extra);
        if (typeof parsed!=="object" || parsed===null || Array.isArray(parsed) ||
            ["actor_id","action_id","revision"].some(k=>k in parsed))
          throw new Error("高级参数须为对象，且不可覆盖行动身份");
        Object.assign(intent,parsed);
      } catch (e) {
        setError(e instanceof Error ? e.message : "高级参数格式无效");
        return;
      }
    }
    setGround(undefined); setArea([]); setSecondPoint(undefined); setHover(undefined);
    void send({...session,op:"act",intent});
  }
  function answer(accept:boolean) {
    if (!decision) return;
    void send({...session,op:"answer",window_id:decision.id,accept,
      ...(accept && choice ? {target_id:choice} : {}),
      ...(accept && reactions && radiant ? {radiant:true} : {}),
      ...(accept && reactions && !lunarBonus ? {lunar_bonus:false} : {}),
    });
  }

  const canConfirm = ready && !!action && !(action.form==="move"&&!selectedRoute) && !(action.form==="attack"&&!targets.length)
    && !(action.id==="core.utilize"&&(!objectId||!interaction));
  const prompt = !action ? "选择下方的行动"
    : action.form==="move" ? selectedRoute ? "再次点击终点或按“确认移动”" : "点击地图上的高亮格子选择终点"
    : action.form==="attack" ? !targetables.length ? "当前武器射程内没有可攻击的目标" : targets.length ? "再次点击目标或按“攻击”" : "点击地图上带红圈的敌人"
    : action.id==="core.utilize" ? "点击地图上的物件"
    : quick.has(action.id) ? "无需目标，直接确认"
    : casting ? aim==="unit" ? action.aim==="self" ? "以自身为中心，可直接施放" : "点击地图上的单位指定目标" : aim==="point" ? "点击地图选择落点或方向" : aim==="secondary" ? "点击地图选择第二落点" : `点击格子加入范围（最多 ${action.area_points_limit || 10} 格）`
    : "点击地图上的单位指定目标";
  const confirmLabel = action?.form==="move" ? "确认移动" : action?.form==="attack" ? "攻击" : casting && action?.form==="cast" ? "施放" : "执行";
  const pointMode = action?.area_points_limit ? "area" : "point";
  const ActionIcon = action ? iconFor(action) : Crosshair;
  const slots = Object.fromEntries(Object.entries(state.spell_slots).map(([rank,left])=>[rank,{remaining:left,max:Math.max(left,state.spell_slot_max?.[rank] ?? left)}]));
  const resourceRows = Object.entries(state.resources).map(([id,r])=>({id,...r}));
  const unitClass = (unit:Unit) => {
    const far = casting && aim==="unit" && range>0 && unit.distance > range + 0.01;
    return ["combat-unit", unit.side==="party"?"party":"enemy", unit.id===state.current_id?"current":"", unit.hp===0?"down":"",
      targets.includes(unit.id)?"selected":"", attackTargets.has(unit.id)?"targetable":"",
      casting && aim==="unit" && unit.id!==actor?.id ? far ? "far" : "aimable" : ""].filter(Boolean).join(" ");
  };
  const tokenFx = fx?.tokens ?? {};
  const aimLine = ready && casting && place && (ground || (aim==="unit" && targets[0] && units.get(targets[0])));
  const aimTo = ground ?? (targets[0] ? units.get(targets[0])?.position : undefined);
  const presentedUnits = state.units.filter(unit=>!unit.banished&&!unit.dead && (unit.visible || unit.controlled));
  const wallAnchors = cutWalls ? [
    ...presentedUnits.map(unit=>board.at(unit.position,unit.altitude)),
    ...shownRoute?.path.map(point=>board.at(point,altitude!==""?Number(altitude):actor?.altitude)) ?? [],
    ...(ground ? [board.at(ground)] : []),
    ...state.map.stair_edges?.flatMap(edge=>[board.at(edge.from),board.at(edge.to)]) ?? [],
    ...state.map.light_sources?.map(source=>board.at(source.position)) ?? [],
  ] : [];
  const walls = wallAnchors.length ? board.drawWalls(wallAnchors) : board.walls;

  return <section className={"combat-panel el-"+element}>
    <header className="combat-heading">
      <div>
        <button className="combat-back" type="button" onClick={onReturn}><ArrowLeft size={16}/>返回剧情</button>
        <h2><Swords size={22}/> {state.phase==="rescue" ? "战场救援" : title || "战场"}</h2>
      </div>
      <div className="combat-heading-status">
        <span className="round-chip">第 <b>{state.round}</b> 轮</span>
        <span className={"turn-chip"+(state.can_act?" mine":"")}>{state.outcome_label || (state.paused ? "已暂停" : (active?.name ?? "")+" 的回合")}</span>
      </div>
    </header>
    {state.host_takeover && <p role="status" className="combat-help">
      {state.can_act
        ? `AI 未能提交有效指令。你可以替 ${actor?.name ?? "当前单位"} ${decision ? "回应当前选择" : "操作本回合剩余行动"}。`
        : `等待主持人为 ${actor?.name ?? "当前单位"} 操作。`}
    </p>}
    {(error || state.error) && <p className="inline-error" role="alert">{error || state.error}</p>}
    {isHost && state.error && state.active && <button type="button" onClick={()=>send({},root+"/battle/retry")} disabled={submitting}>重试自动战斗</button>}
    {state.end_conditions.length>0 && <ul className="combat-objectives">{state.end_conditions.map(rule=><li key={rule.id}>{rule.description}</li>)}</ul>}
    <div className="combat-layout">
      <div className="combat-board-wrap">
        <BattleMapViewport key={state.encounter_id} width={board.width} height={board.height}
          focus={active && (active.visible || active.controlled) ? board.at(active.position, active.altitude) : undefined}
          rotation={rotation} onRotate={setRotation}
          rotationFocus={ground ? board.at(ground) : undefined}
          cutWalls={cutWalls} onToggleWalls={board.walls.some(wall=>wall.cap) ? ()=>setCutWalls(value=>!value) : undefined}
          showGrid={showGrid} onToggleGrid={()=>setShowGrid(value=>!value)} onLeave={()=>setHover(undefined)}>
          <defs>
            {[...new Set(state.map.regions.map(region=>region.elevation_ft))].map(z=>
              <pattern key={z} id={`${paintId}-stone-${z}`} patternUnits="userSpaceOnUse" width="230" height="230" patternTransform={board.floorTransform(z)}>
                <rect width="230" height="230" fill="#645948"/>
                <image href={stoneTexture} width="230" height="230"/>
              </pattern>
            )}
            <pattern id={`${paintId}-cliff`} patternUnits="userSpaceOnUse" width="156" height="156">
              <rect width="156" height="156" fill="#423a35"/>
              <image href={cliffTexture} width="156" height="156"/>
            </pattern>
            <linearGradient id={`${paintId}-depth`} x2="0%" y2="100%">
              <stop stopColor="#221a16" stopOpacity=".08"/><stop offset=".72" stopColor="#161017" stopOpacity=".37"/>
              <stop offset="1" stopColor="#08080d" stopOpacity=".85"/>
            </linearGradient>
            <linearGradient id="token-metal" x1="0%" x2="10%" y1="0%" y2="100%">
              <stop offset="0%" stopColor="#fff4d6" stopOpacity=".31"/>
              <stop offset="100%" stopColor="#090c18" stopOpacity=".35"/>
            </linearGradient>
            <radialGradient id={`${paintId}-glow`}><stop offset="0" stopColor="currentColor" stopOpacity=".9"/><stop offset="1" stopColor="currentColor" stopOpacity="0"/></radialGradient>
          </defs>
          {board.tiles.flatMap(tile=>tile.rim.filter(edge=>!edge.front).map(edge=>
            <g key={`rim:${pointKey(tile.position)}:${edge.index}`} className="cave-rim" pointerEvents="none">
              <polygon points={edge.face} fill={`url(#${paintId}-cliff)`}/>
              <polygon points={edge.cap} fill={`url(#${paintId}-stone-${tile.region.elevation_ft})`}/>
            </g>
          ))}
          {board.tiles.map(tile=>{
            const {position:p,region,index} = tile, key=pointKey(p);
            const light = state.lighting?.[p.y]?.[p.x];
            const chosenPoint = key===pointKey(ground)||key===pointKey(secondPoint)||area.some(item=>pointKey(item)===key);
            const inRange = range && actor && Math.hypot((center(p).x-center(actor.position).x)/10,
              (center(p).y-center(actor.position).y)/10, region.elevation_ft-actorHeight-actor.altitude) <= range+0.00001;
            const enabled = ready && !!action && (action.form==="move" ? possible.has(key) : (casting || action.form==="utility") && aim!=="unit");
            const top = tile.top;
            return <g key={key}>
              {tile.faces.map(face=><g key={face.index} className="combat-riser" aria-hidden="true" pointerEvents="none">
                <polygon points={face.polygon} fill={`url(#${paintId}-cliff)`}/>
                <polygon points={face.polygon} fill={`url(#${paintId}-depth)`}/>
                <polygon points={face.polygon} className={`cliff-light ${face.lower ? state.lighting?.[face.lower.y]?.[face.lower.x] ?? "" : ""}`}/>
                <polyline points={face.lip} className="rock-lip"/>
              </g>)}
              {detailedFloor && !groundGaps.has(key) && <polygon points={top} fill={`url(#${paintId}-stone-${region.elevation_ft})`} className="board-stone" aria-hidden="true" pointerEvents="none"/>}
              {detailedFloor && !groundGaps.has(key) && <polygon points={top} className={`terrain-light ${light ?? ""}`} aria-hidden="true" pointerEvents="none"/>}
              <polygon points={top} className={`combat-tile ${detailedFloor?"":"matte"} region-${index%5} ${light ? "light-"+light : ""} ${region.elevation_ft?"raised":""} ${groundGaps.has(key)?"gap":""} ${zoneCells.has(key)?"zone":""} ${inRange?"in-range":""} ${action?.form==="move"&&possible.has(key)?"reachable":""} ${routeCells.has(key)?(selectedRoute?"route":"route-preview"):""} ${previewCells.has(key)?"area-preview":""} ${chosenPoint?"chosen":""} ${enabled?"pickable":""}`}
              role={enabled?"button":undefined} tabIndex={enabled?0:undefined} aria-label={`坐标 ${p.x}, ${p.y} · ${region.name} · 高度 ${region.elevation_ft} 尺${light ? " · "+LIGHT_LABEL[light] : ""}${previewCells.has(key)?" · 法术范围":""}`}
              onClick={()=>pickPoint(p)} onMouseEnter={()=>enabled&&setHover(p)}
              onKeyDown={e=>{ if(e.key==="Enter" || e.key===" ") { e.preventDefault();pickPoint(p); } }}>
              <title>{region.name} · {p.x},{p.y} · {region.elevation_ft} 尺{light ? " · "+LIGHT_LABEL[light] : ""}</title>
              </polygon>

            </g>;
          })}
          {board.stairways.map(stairway=><g key={stairway.id} className="raised-stair" pointerEvents="none">
            {stairway.steps.map(step=><g key={step.top}>
              <polygon points={step.riser} className="stair-riser"/>
              <polygon points={step.top} className="stair-top" style={{fill:`url(#${paintId}-stone-${stairway.zStart})`}}/>
            </g>)}
            <title>楼梯 · {stairway.zStart} 尺至 {stairway.zEnd} 尺</title>
          </g>)}
          {board.tiles.flatMap(tile=>tile.rim.filter(edge=>edge.front).map(edge=>
            <g key={`rim:${pointKey(tile.position)}:${edge.index}`} className="cave-rim front" pointerEvents="none">
              <polygon points={edge.face} fill={`url(#${paintId}-cliff)`}/>
              <polygon points={edge.cap} fill={`url(#${paintId}-stone-${tile.region.elevation_ft})`}/>
            </g>
          ))}
          {state.map.light_sources?.map((source,i)=>{
            const p=board.at(source.position);
            const campfire=source.bright_ft>0 && (
              state.objects.some(obj=>!obj.carried_by && pointKey(obj.position)===pointKey(source.position) && /篝火|营火|campfire/i.test(obj.name))
              || state.map.regions.some(r=>/篝火|营火|campfire/i.test(r.name) && r.runs.some(([y,x,n])=>
                source.position.y===y && source.position.x>=x && source.position.x<x+n))
            );
            return <g key={i} className={`raised-light ${source.bright_ft ? "bright" : "dim"}`} transform={`translate(${p.x},${p.y})`} pointerEvents="none">
              <ellipse rx={campfire?38:17} ry={campfire?23:11} fill={`url(#${paintId}-glow)`}/>
              {campfire && <image href={campfireSprite} width={43} height={48} x={-21.5} y={-39} preserveAspectRatio="xMidYMax meet"/>}
              <title>{campfire?"篝火":"环境光源"}</title>
            </g>;
          })}
          {showGrid && board.labels.map(label=><g key={label.id} className="terrain-callout" pointerEvents="none"
            transform={`translate(${label.position.x},${label.position.y})`}>
            <path d="M0 0L-10 -17H-21"/><circle r={2.5}/>
            <text x={-21} y={-24} className="raised-terrain-label">{label.text}</text>
          </g>)}
          {place && shownRoute && action?.form==="move" && <polyline className={"combat-route-line"+(selectedRoute?"":" preview")} points={[place,...shownRoute.path].map((point,index)=>{
            const flight=index>0 && altitude!=="" ? Number(altitude) : active?.altitude;
            const c=board.at(point,flight);
            return `${c.x},${c.y}`;
          }).join(" ")}/>}
          {aimLine && aimTo && <line className="combat-aim-line" x1={board.at(place!,active?.altitude).x} y1={board.at(place!,active?.altitude).y} x2={board.at(aimTo, ground ? 0 : units.get(targets[0])?.altitude).x} y2={board.at(aimTo, ground ? 0 : units.get(targets[0])?.altitude).y}/>}
          {[ground && action?.form!=="move" ? {p:ground, k:"primary"} : null, secondPoint ? {p:secondPoint, k:"secondary"} : null].filter(Boolean).map(m=>{
            const c=board.at(m!.p);
            return <g key={m!.k} className={"combat-reticle "+m!.k} transform={`translate(${c.x},${c.y})`} pointerEvents="none">
              <circle r={14}/><path d="M-20 0h9M11 0h9M0-20v9M0 11v9"/>
            </g>;
          })}
          {shownRoute && action?.form==="move" && [place,...shownRoute.path].filter((p):p is Point=>!!p).map((point,index)=>{
            const c=board.at(point,index>0 && altitude!=="" ? Number(altitude) : active?.altitude);
            const end=index===shownRoute.path.length;
            return <g key={pointKey(point)} className="board-route-mark" transform={`translate(${c.x},${c.y})`} pointerEvents="none">
              <circle r={end?5:2.6}/>
              {end && <g transform="translate(0 -21)">
                <rect x={-23} y={-10} width={46} height={18} rx={3}/>
                <text y={3}>{shownRoute.cost} 尺</text>
              </g>}
            </g>;
          })}
          {[
          ...walls.map(({wall,depth,bottom,crest,face,cap,end,cut})=>({
            depth, node:<g key={wall.id} className={`raised-obstacle ${wall.kind} ${cap?"stone-wall":""} ${cut?"cutaway":""} ${wall.is_open?"open":""}`} pointerEvents="none">
              {!wall.is_open && <polygon points={face}/>}
              {!wall.is_open && wall.kind==="wall" && <>
                <polygon points={face} style={{fill:`url(#${paintId}-cliff)`}}/>
                <polygon points={face} style={{fill:`url(#${paintId}-depth)`}}/>
              </>}
              {end && <polygon points={end} className="stone-end" style={{fill:`url(#${paintId}-cliff)`}}/>}
              {cap && <polygon className="stone-crest" points={cap} style={{fill:`url(#${paintId}-cliff)`}}/>}
              {!cap && <polyline points={points(wall.is_open ? bottom : crest)}/>}
              <title>{wall.name}</title>
            </g>,
          })),
          ...state.objects.filter(obj=>!obj.carried_by&&!obj.map_obstacle).map(obj=>{
            const c=board.at(obj.position);
            const open=obj.condition==="open";
            const footprint=obj.cells.length ? obj.cells : [obj.position];
            const floor=obj.display_kind==="bridge" || (obj.display_kind==="door" && open);
            return {depth:board.depth(obj.position), node:<g key={obj.id} className={`combat-object ${obj.display_kind ?? "object"}${obj.id===objectId||targets.includes(obj.id)?" selected":""}`}
              role="button" tabIndex={0} aria-label={obj.name} onClick={()=>action?.form==="move" ? pickPoint(obj.position) : pickObject(obj)}
              onKeyDown={event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();if(action?.form==="move")pickPoint(obj.position);else pickObject(obj);}}}>
              {floor ? footprint.map(p=><polygon key={pointKey(p)} points={board.polygon(p,3)}
                onClick={event=>{if(action?.form==="move"){event.stopPropagation();pickPoint(p);}}}/>
              ) : <rect x={c.x-9} y={c.y-14} width={18} height={21} rx={3}/>}
              <title>{obj.name}</title>
            </g>};
          }),
          ...state.units.filter(unit=>!unit.banished&&!unit.dead && (unit.visible || unit.controlled)).map(unit=>{
            const c=board.at(unit.position,unit.altitude), pct=unit.max_hp?Math.max(0,Math.min(1,unit.hp/unit.max_hp)):0;
            const motion = tokenFx[unit.id];
            const portrait = pieces.get(unit.id);
            const toward = motion?.toward ? {x:board.at(motion.toward).x-c.x, y:board.at(motion.toward).y-c.y} : {x:0,y:0};
            const len = Math.hypot(toward.x,toward.y)||1;
            const anchor = board.at(unit.position);
            return {depth:board.depth(unit.position), node:<g key={unit.id} className={unitClass(unit)} style={{transform:`translate(${c.x}px,${c.y}px)`}}
                role="button" tabIndex={0} aria-label={`${unit.name} ${unit.hp} 生命值`} onClick={()=>selectUnit(unit)}
                onKeyDown={e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();selectUnit(unit);}}}>
              <g key={motion ? `${fx?.id}:${motion.kind}` : "still"} className={motion ? "fx-"+motion.kind : undefined}
                 style={motion ? {animationDelay:`${motion.delay}ms`, ["--dx" as string]:`${toward.x/len*14}px`, ["--dy" as string]:`${toward.y/len*14}px`} : undefined}>
                {unit.altitude>0 && <line className="air-anchor" x1={0} y1={5} x2={anchor.x-c.x} y2={anchor.y-c.y}/>}
                <ellipse className="token-shadow" cy={4} rx={24} ry={9} transform={`translate(${anchor.x-c.x} ${anchor.y-c.y})`}/>
                <ellipse className="token-base" cy={2} rx={20} ry={8}/>
                {portrait && <g className="miniature">
                  <ellipse className="token-ring" cy={2} rx={20} ry={8}/>
                  <image href={portrait} x={-28} y={-55} width={56} height={56} preserveAspectRatio="xMidYMax meet"/>
                  <rect className="mini-hp-track" x={-12} y={12} width={24} height={3.5} rx={1.75}/>
                  <rect className="mini-hp" x={-12} y={12} width={24*pct} height={3.5} rx={1.75}/>
                </g>}
                {!portrait && <g transform="translate(0 -17)">
                  <circle className="token-ring" r={19}/>
                  <circle className="token-hp" r={19} strokeDasharray={`${pct*119.4} 119.4`} transform="rotate(-90)"/>
                  <circle className="token-body" r={15}/>
                  <circle className="token-shine" r={14} fill="url(#token-metal)"/>
                  <text y={4}>{labels.get(unit.id)}</text>
                </g>}
                {unit.altitude>0&&<text className="combat-alt" y={portrait?-57:-25}>↑{unit.altitude}</text>}
              </g>
              <title>{unit.name} · {unit.hp}/{unit.max_hp} HP{unit.altitude ?` · 高度 ${unit.altitude} 尺`:""}</title>
            </g>};
          }),
          ].sort((a,b)=>a.depth-b.depth).map(item=>item.node)}
          {fx && <FxLayer key={fx.id} batch={fx} board={board} paintId={paintId}/>}
        </BattleMapViewport>
        {state.lighting && <div className="combat-lighting-key" aria-label="地面光照图例">
          {Object.entries(LIGHT_LABEL).map(([level, label]) => <span key={level}>
            <i className={"light-"+level} aria-hidden="true"/>{label}
          </span>)}
        </div>}
        <div className="combat-board-hint" role="status">
          <ActionIcon size={15}/>
          <span>{state.can_act && !decision ? prompt : decision ? decision.label : state.paused ? "战役已暂停" : state.busy ? "DM 正在准备战场" : state.driver==="human" ? "等待控制该角色的玩家" : state.driver==="dm" ? "敌方正在行动" : "AI 队友正在行动"}</span>
          {shownRoute && action?.form==="move" && <b className="route-cost"><Footprints size={13}/>{shownRoute.cost} 尺</b>}
          {shownRoute && action?.form==="move" && shownRoute.opportunity.length>0 && <strong>可能触发借机攻击 · {shownRoute.opportunity.join("、")}</strong>}
          {previewCells.size>0 && <b>法术范围 · {previewCells.size} 格</b>}
          {currentPreview?.error && <strong>{currentPreview.error}</strong>}
        </div>
        {state.can_act && !decision && <ActionBar actions={state.actions} selected={actionId} disabled={submitting} onPick={a=>reset(a)} slots={state.spell_slots}/>}
      </div>
      <div className="combat-controls">
        <section className="combat-initiative">
          <h3>先攻顺序</h3>
    <ol className="combat-order" aria-label="先攻顺序">
      {state.order.map(id=>units.get(id)).filter((u):u is Unit=>!!u).map(unit=>
       <li key={unit.id} className={`${unit.side==="party"?"party":"enemy"} ${unit.id===state.current_id?"current":""} ${unit.dead||unit.banished?"removed":""} ${targets.includes(unit.id)?"selected":""}`}
         onClick={()=>selectUnit(unit)}>
        <b>{unit.initiative}</b>
        {unit.human || unit.companion_id ? <Portrait name={unit.name} companionId={unit.companion_id} human={unit.human} size="sm" circle />
          : pieces.has(unit.id) && pieces.get(unit.id) && <img className="initiative-mini" src={pieces.get(unit.id)} alt=""/>}
        <span>{unit.name}<small>{unit.banished?"离场":unit.dead?"死亡":unit.hp===0?(unit.stable?"已稳定":"濒死"):`${unit.hp}/${unit.max_hp}`}{companionName(unit.companion_id) && ` · 由 ${companionName(unit.companion_id)} 饰演`}</small></span>
        <i className="order-hp"><i style={{width:`${unit.max_hp?Math.max(0,Math.min(100,unit.hp/unit.max_hp*100)):0}%`}}/></i>
       </li>)}
    </ol>
        </section>
        <div className="combat-unit-summary">
          <div><h3>{actor?.name}</h3><small>{actor?.hp}/{actor?.max_hp} HP{actor?.temp_hp ?` · 临时 ${actor.temp_hp}`:""}</small></div>
          <span className="summary-hp"><i style={{width:`${actor?.max_hp?Math.max(0,Math.min(100,actor.hp/actor.max_hp*100)):0}%`}}/></span>
        </div>
        <ActionEconomy budget={state.budget} movementMax={movementMax}/>
        <SlotTrack slots={slots} recovery={state.slot_recovery ?? "long"}/>
        {resourceRows.length>0 && <div className="combat-class-resources"><span className="section-label">职业资源</span><ResourceGrid rows={resourceRows}/></div>}
        {decision ? <div className="combat-decision">
          <h3><Shield size={17}/>{decision.label}</h3>
          <p>{decision.subject_id ? units.get(decision.subject_id)?.name : ""} {state.can_act ? decision.description || "请选择如何回应。" : `等待 ${actor?.name} 回应`}</p>
          {allowed && decision.target_ids.length>0 && <div className="chip-row" role="radiogroup" aria-label="选择结算目标">{decision.target_ids.map((id,index)=>
            <button type="button" key={id} role="radio" aria-checked={choice===id} className={"pick-chip"+(choice===id?" on":"")} onClick={()=>setChoice(id)}>
              {decision.target_labels?.[id] || units.get(id)?.name || objects.get(id)?.name || state.weapons.find(w=>w.id===id)?.name || OPTIONS[id] || `选项 ${index+1}`}
            </button>)}</div>}
          {allowed && reactions && decision.option?.includes("radiant") && <label className="combat-check"><input type="checkbox" checked={radiant} onChange={e=>setRadiant(e.target.checked)}/>光耀伤害</label>}
          {allowed && reactions && decision.option?.includes("lunar") && <label className="combat-check"><input type="checkbox" checked={lunarBonus} onChange={e=>setLunarBonus(e.target.checked)}/>月相加值</label>}
          {state.can_act && <div className="combat-buttons"><button type="button" className="go" disabled={!allowed || !!decision.target_ids.length&&!choice} onClick={()=>answer(true)}><Check size={15}/>接受</button><button type="button" disabled={!allowed} onClick={()=>answer(false)}><X size={15}/>跳过</button></div>}
        </div> : state.can_act ? <div className="combat-composer">
          {action && <header>
            <span className={"composer-icon cost-"+(costOf(action)??"none")}><ActionIcon size={18}/></span>
            <div><strong>{action.name}</strong><small>{[costOf(action) && COST_LABEL[costOf(action)!], action.rank ? `${action.rank}环` : action.rank===0 ? "戏法" : "", rangeLabel(action.range)].filter(Boolean).join(" · ")}</small></div>
          </header>}
          {action?.form==="move" && state.can_fly && <label className="combat-field">目标高度（尺）<input aria-label="移动目标高度" type="number" min={0} max={300} placeholder={String(actor?.altitude ?? 0)} value={altitude} onChange={e=>{setAltitude(e.target.value);setGround(undefined);}}/>{altLoading && <small>正在计算路线</small>}</label>}
          {action?.form==="attack" && <div className="chip-row" aria-label="武器">{state.weapons.map(w=>
            <button type="button" key={w.id} className={"pick-chip"+(w.id===weaponId?" on":"")} onClick={()=>{setWeaponId(w.id);setWeaponVariant(0);setTargets([]);}}>
              {w.mode==="ranged"?<Crosshair size={13}/>:<Sword size={13}/>}{w.name}<small>{w.normal_reach ? `${w.normal_reach}/${w.reach}` : w.reach} 尺</small>
            </button>)}</div>}
          {action?.form==="attack" && (weapon?.variants?.length ?? 0)>1 && <div className="chip-row" aria-label="攻击方式">{weapon?.variants?.map((use,index)=>
            <button type="button" key={index} className={"pick-chip"+(index===(weapon?.variants?.[weaponVariant]?weaponVariant:0)?" on":"")} onClick={()=>{setWeaponVariant(index);setTargets([]);}}>
              {use.use==="thrown" ? "投掷" : use.use==="ranged" ? "远程" : use.two_handed ? "双手近战" : "单手近战"}<small>{use.reach} 尺</small>
            </button>)}</div>}
          {!!itemOptions?.length && <div className="chip-row" aria-label="物品">{itemOptions.map(item=>
            <button type="button" key={item.id} className={"pick-chip"+(item.id===selectedItem?.id?" on":"")} onClick={()=>setItemId(item.id)}>{item.name}<small>×{item.quantity}</small></button>)}</div>}
          {action?.id==="core.utilize" && <>
            <div className="chip-row" aria-label="物件">{contact.map(o=><button type="button" key={o.id} className={"pick-chip"+(o.id===objectId?" on":"")} onClick={()=>{setObjectId(o.id);setInteraction(o.interactions[0]||"");}}>{o.name}</button>)}</div>
            {objectId && <div className="chip-row" aria-label="交互">{objects.get(objectId)?.interactions.map((id,index)=><button type="button" key={id} className={"pick-chip"+(id===interaction?" on":"")} onClick={()=>setInteraction(id)}>{objects.get(objectId)?.interaction_labels?.[id] || OPTIONS[id] || `交互选项 ${index+1}`}</button>)}</div>}
          </>}
          {casting && action && <>
            {action.slots.length>1 && <div className="chip-row" aria-label="环位">{action.slots.map(rank=>
              <button type="button" key={rank} className={"pick-chip slot"+((slot??action.slots[0])===rank?" on":"")} onClick={()=>setSlot(rank)}>
                {rank===0?"戏法":`${rank} 环`}{rank>0 && <small>余 {state.spell_slots[String(rank)] ?? 0}</small>}
              </button>)}</div>}
            {action.options.length>0 && <div className="chip-row" aria-label="效果">{action.options.map((value,index)=>
              <button type="button" key={value} className={"pick-chip"+(option===value?" on":"")} onClick={()=>setOption(option===value?"":value)}>
                {action.id==="monk.unarmed.control" ? value==="grapple" ? "擒抱" : "推撞"
                  : action.id==="feat.telekinetic.shove" ? value==="push" ? "推离" : "拉近"
                  : action.items?.find(item=>item.id===value)?.name || state.weapons.find(w=>w.id===value)?.name
                    || OPTIONS[value] || `选项 ${index+1}`}
              </button>)}</div>}
            <div className="aim-toggle" role="radiogroup" aria-label="瞄准方式">
              {([["unit","选单位"],[pointMode,pointMode==="area"?"选范围":"选落点"]] as const).map(([mode,label])=>
                <button type="button" key={mode} role="radio" aria-checked={aim===mode} className={aim===mode?"on":""} onClick={()=>setAim(mode)}>{label}</button>)}
            </div>
          </>}
          {needsTarget && (targets.length>0 || ground) && <div className="target-list" aria-label="已选目标">
            {targets.map(id=><span key={id} className="target-chip">
              <Crosshair size={12}/>{units.get(id)?.name || objects.get(id)?.name || id}
              {action && (ALLOCATIONS.has(action.id) || action.id==="spell.magic-missile") &&
                <input aria-label={`${units.get(id)?.name || id}${action.id==="spell.magic-missile"?"飞弹数":"分配值"}`} type="number" min={1} value={allocations[id] ?? (action.id==="spell.magic-missile"?"1":"")} onChange={e=>setAllocations(current=>({...current,[id]:e.target.value}))}/>}
              <button type="button" aria-label="移除目标" onClick={()=>setTargets(t=>t.filter(v=>v!==id))}><X size={11}/></button>
            </span>)}
            {ground && action?.form!=="move" && <span className="target-chip point"><Crosshair size={12}/>落点 {pointKey(ground)}<button type="button" aria-label="清除落点" onClick={()=>setGround(undefined)}><X size={11}/></button></span>}
          </div>}
          {action?.form==="attack" && <label className="combat-check"><input type="checkbox" checked={mastery} onChange={e=>setMastery(e.target.checked)}/>使用武器精通</label>}
          {action?.haste && <label className="combat-check"><input type="checkbox" checked={useHaste} onChange={e=>setUseHaste(e.target.checked)}/>使用加速术动作</label>}
          {action && action.form!=="move" && <details className="combat-advanced"><summary>更多选项</summary>
            <div className="combat-inputs">
              {casting && <label>地图选点<select aria-label="地图选点" value={aim} onChange={e=>setAim(e.target.value as AimMode)}><option value="unit">选单位</option><option value="point">落点或方向 {pointKey(ground)}</option><option value="secondary">第二落点 {pointKey(secondPoint)}</option><option value="area">范围格 {area.length} 个</option></select></label>}
              <label>检定技能<select value={skill} onChange={e=>setSkill(e.target.value)}><option value="">默认</option>{Object.entries(SKILLS).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
              <label>第二目标<select value={secondTarget} onChange={e=>setSecondTarget(e.target.value)}><option value="">不指定</option>{targetables.map(u=><option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
              {!action.options.length && <label>变体选项<input value={option} onChange={e=>setOption(e.target.value)}/></label>}
              <label>数量或半径<input type="number" min="1" value={diceCount} onChange={e=>setDiceCount(e.target.value)}/></label>
              <label>目标高度（尺）<input type="number" min="0" value={altitude} onChange={e=>setAltitude(e.target.value)}/></label>
              {!!action.feat_payments?.length&&<label>专长免费施法<select value={payment} onChange={e=>{
                setPayment(e.target.value);
                if(e.target.value&&action.rank!==null)setSlot(action.rank);
              }}><option value="">使用普通施法</option>{action.feat_payments.map(value=>
                <option key={value} value={value}>{value.startsWith("feat.ritual-caster")?"快速仪式":"消耗专长免费次数"}</option>)}</select></label>}
              {!action.feat_payments?.length&&<label>特殊费用<input value={payment} onChange={e=>setPayment(e.target.value)}/></label>}
              {mastery && <><label>覆盖精通<select value={override} onChange={e=>setOverride(e.target.value)}><option value="">武器默认</option><option value="push">推离</option><option value="sap">削弱</option><option value="slow">缓速</option></select></label>
                <label>推离距离<select value={pushDistance} onChange={e=>setPushDistance(Number(e.target.value))}><option value={10}>10 尺</option><option value={5}>5 尺</option><option value={0}>0 尺</option></select></label></>}
              {action.form==="cast"&&<label className="combat-check"><input type="checkbox" checked={quickened} onChange={e=>setQuickened(e.target.checked)}/>瞬发施法</label>}
              {action.form==="cast" && !!state.metamagic?.length && <label>超魔法<select value={meta} onChange={e=>setMeta(e.target.value)}><option value="">无</option>{state.metamagic.map(key=><option value={key} key={key}>{META[key]||key}</option>)}</select></label>}
              {meta==="transmuted" && <>
                <label>原伤害类型<select value={fromType} onChange={e=>setFromType(e.target.value)}><option value="">请选择</option>{Object.entries(DAMAGE).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
                <label>替换伤害类型<select value={toType} onChange={e=>setToType(e.target.value)}><option value="">请选择</option>{Object.entries(DAMAGE).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label>
              </>}
              {(action.sculpt||meta==="careful")&&<label>{meta==="careful"?"谨慎保护":"塑形保护"}<select multiple value={protectedIds} onChange={e=>setProtectedIds(Array.from(e.currentTarget.selectedOptions).map(o=>o.value))}>{targetables.map(u=><option key={u.id} value={u.id}>{u.name}</option>)}</select></label>}
            </div>
            <label className="combat-field">高级参数<textarea value={extra} onChange={e=>setExtra(e.target.value)} placeholder='例如 {"allocations":{"目标ID":10}}'/></label>
          </details>}
          <div className="combat-buttons">
            <button type="button" className="go" disabled={!canConfirm} onClick={submit}><ActionIcon size={16}/>{confirmLabel}</button>
            <button type="button" disabled={!ready} onClick={()=>send({...session,op:"end_turn"})}><SkipForward size={16}/>结束回合</button>
          </div>
        </div> : <p role="status" className="combat-help">{state.paused?"战役已暂停":state.busy?"DM 正在准备战场":state.driver==="human"?"等待控制该角色的玩家":state.driver==="dm"?"敌方正在行动":"AI 队友正在行动"}。</p>}
      </div>
    </div>
    <section className="combat-log" aria-label="战斗记录"><h3><Dices size={16}/>战斗记录</h3>
      <ol>{state.events.map((event,index)=>({text:describe(event,units,objects),index,tone:LOG_TONE[event.kind]??""})).filter(e=>e.text).reverse().map(e=><li key={e.index} className={e.tone}>{e.text}</li>)}</ol>
    </section>
    {isHost && state.active && <details className="combat-abort"><summary>主持者操作</summary><button type="button" disabled={submitting} onClick={()=>{if(window.confirm("结束当前交战并将战果交给 DM？")) void send({},root+"/battle/abort");}}>结束交战</button></details>}
  </section>;
}

function ActionBar({actions,selected,disabled,onPick,slots}:{actions:Action[];selected:string;disabled:boolean;onPick:(a:Action)=>void;slots:Record<string,number>}) {
  const [category,setCategory] = useState<number>();
  const groups = GROUPS.map(([, ,test])=>actions.filter(test));
  const selectedGroup = groups.findIndex(rows=>rows.some(action=>action.id===selected));
  const activeGroup = category !== undefined && groups[category].length ? category : selectedGroup >= 0 ? selectedGroup : groups.findIndex(rows=>rows.length);
  return <nav className="combat-actionbar" aria-label="行动">
    <div className="action-tabs" role="group" aria-label="行动分类">
      {GROUPS.map(([label,Icon],index)=><button key={label} type="button"
        aria-label={`切换到${label}`} aria-pressed={activeGroup===index} disabled={disabled || !groups[index].length}
        onClick={()=>setCategory(index)}><Icon size={17}/>{label}</button>)}
    </div>
    <div className="action-tiles">{(groups[activeGroup] ?? []).map(a=>{
          const Icon = iconFor(a), cost = costOf(a);
          const noSlot = !!a.rank && !a.slots.some(rank=>(slots[String(rank)] ?? 0)>0) && !a.feat_payments?.length;
          return <button type="button" key={a.id} aria-label={a.name} aria-pressed={a.id===selected} disabled={disabled}
            className={"action-tile"+(a.id===selected?" on":"")+(a.form==="cast"?" spell el-"+(a.heals?"heal":a.elements?.[0]??"arcane"):"")+(noSlot?" dim":"")}
            title={[a.name, cost && COST_LABEL[cost], rangeLabel(a.range)].filter(Boolean).join(" · ")} onClick={()=>onPick(a)}>
            <Icon size={20}/>
            <span>{a.name}</span>
            {cost && cost!=="free" && <i className={"cost-pip "+cost} aria-hidden="true"/>}
            {a.form==="cast" && <em>{a.rank ? a.rank+"环" : "戏法"}</em>}
          </button>;
    })}</div>
  </nav>;
}

function ActionEconomy({budget,movementMax}:{budget:Snapshot["budget"];movementMax:number}) {
  const token = (kind:"action"|"bonus"|"reaction", label:string, count:number) =>
    <span className={"economy-token "+kind+(count>0?" ready":"")} aria-label={`${label} ${count}`}>
      <i aria-hidden="true"/>{label}{count>1 && <b>×{count}</b>}
    </span>;
  const segments = Math.max(1, Math.round(movementMax/5));
  const left = Math.round(budget.movement/5);
  return <div className="combat-economy">
    <div className="economy-tokens">
      {token("action","动作",budget.actions)}
      {token("bonus","附赠",budget.bonus_actions)}
      {token("reaction","反应",budget.reactions)}
    </div>
    <div className="economy-move" aria-label={`移动 剩余 ${budget.movement} 尺`}>
      <Footprints size={14}/>
      <span className="move-track">{Array.from({length:Math.min(segments,24)},(_,i)=><i key={i} className={i<left?"on":""}/>)}</span>
      <b>{budget.movement}<small> 尺</small></b>
    </div>
    {budget.extra_attacks>0 && <div className="economy-extra"><Swords size={13}/>追加攻击<Pips remaining={budget.extra_attacks} maximum={budget.extra_attacks}/></div>}
  </div>;
}

const ELEMENT_COLORS:Record<string,string> = {
  fire:"#ff8a3d", cold:"#8fd8ff", lightning:"#fff27a", thunder:"#b7c4ff", radiant:"#ffe9a3", necrotic:"#9a7bd6",
  force:"#d7a8ff", psychic:"#ff9de3", acid:"#a8ef6c", poison:"#7fd16a", heal:"#8ff0a4", physical:"#ffe2c8", arcane:"#e6c6ff",
  slashing:"#ffe2c8", piercing:"#ffe2c8", bludgeoning:"#ffe2c8",
};
function FxLayer({batch,board,paintId}:{batch:FxBatch;board:ReturnType<typeof raisedBoard>;paintId:string}) {
  return <g className="combat-fx" pointerEvents="none">
    {batch.items.map((item,i)=>{
      const style = {animationDelay:`${item.delay}ms`, color:"element" in item ? ELEMENT_COLORS[item.element] ?? ELEMENT_COLORS.arcane : undefined};
      if (item.kind==="area") return <g key={i} className="fx-area" style={style}>{item.cells.map(cell=><polygon key={pointKey(cell)} points={board.polygon(cell,2)}/>)}</g>;
      if (item.kind==="projectile") {
        const a=board.at(item.from), b=board.at(item.to), dx=b.x-a.x, dy=b.y-a.y, angle=Math.atan2(dy,dx)*180/Math.PI;
        return <g key={i} transform={`translate(${a.x},${a.y})`}>
          <g className={"fx-projectile "+item.style} style={{...style, ["--tx" as string]:`${dx}px`, ["--ty" as string]:`${dy}px`}}>
            <g transform={`rotate(${angle})`}>{item.style==="arrow"
              ? <><path d="M-16 0h22" className="shaft"/><path d="M6-4l6 4-6 4z" className="head"/></>
              : <><path d="M-26 0h22" className="trail"/><circle r={6} className="core"/><circle r={13} fill={`url(#${paintId}-glow)`}/></>}</g>
          </g>
        </g>;
      }
      const c = board.at("at" in item ? item.at : {x:0,y:0});
      if (item.kind==="impact") return <g key={i} transform={`translate(${c.x},${c.y})`}><g className={"fx-impact"+(item.strong?" strong":"")} style={style}>
        <circle r={20}/>{Array.from({length:8},(_,k)=><path key={k} d="M0-14v-9" transform={`rotate(${k*45})`}/>)}</g></g>;
      if (item.kind==="slash") {
        const from=board.at(item.from), angle=Math.atan2(c.y-from.y,c.x-from.x)*180/Math.PI;
        return <g key={i} transform={`translate(${c.x},${c.y}) rotate(${angle+90})`}><path className="fx-slash" style={style} d="M-18-14Q0 6 18-14"/></g>;
      }
      if (item.kind==="heal") return <g key={i} transform={`translate(${c.x},${c.y})`}><g className="fx-heal" style={{...style,color:ELEMENT_COLORS.heal}}>
        {[-12,-4,6,13].map((x,k)=><path key={k} d="M0-4v8M-4 0h8" transform={`translate(${x},${(k%2)*6})`} style={{animationDelay:`${item.delay+k*90}ms`}}/>)}<circle r={18}/></g></g>;
      return <g key={i} transform={`translate(${c.x},${c.y-26-(item.lift??0)})`}><text className={"fx-text "+item.tone} style={style}>{item.text}</text></g>;
    })}
  </g>;
}

