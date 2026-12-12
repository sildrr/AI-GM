import { StoryRolls } from "./story-rolls";
import { investigatorPortrait } from "./coc-portraits";
import { StoryStage } from "./story-stage";
import {CocCheck, CocInvestigator, CocKeeper, type CocCatalog, type CocPending, type CocConflict, type Investigator} from "./coc";
import {RuleState} from "./rule-state";
import {RuleDecisions} from "./rule-decisions";
import React, { Fragment, useEffect, useState, useRef, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  Flame,
  Plus,
  Settings,
  ArrowRight,
  ArrowDown,
  Sparkles,
  Users,
  BookOpen,
  Dices,
  Send,
  Play,
  Pause,
  Download,
  X,
  Check,
  ChevronDown,
  Shield,
  Bot,
  UserRound,
  ScrollText,
  Link,
  LoaderCircle,
  Upload,
  Compass,
  ChevronRight,
  Menu,
  LogOut,
  Crown,
  Cpu,
  Heart,
  Feather,
  TriangleAlert,
  CircleCheck,
  Copy,
  UserPlus,
  KeyRound,
  Drama,
  Hourglass,
  GitBranch,
  MessageCircle,
} from "lucide-react";
import "./style.css";
import { requestId } from "./request-id";
import { RestPanel, TableDock, TableProfilePanel, type TableProfile, type TableRestState, type StoryPowerState } from "./table-play";
import { TradeDialog } from "./inventory";
import { BattleLab as BattleEncounter } from "./battle/Encounter";
import { CombatPanel } from "./battle/CombatPanel";
import { ChatComposer, ChatGuests, ChatLog, useCompanionChat } from "./companion-chat";
import { COMPANION_NAMES } from "./companion-options";
import { AdventureLibrary, AdventureSelect } from "./adventure";
import { DndCampaign, DndCombat, DndReference, DndSheet, DndHost, PartyPreparation, PendingChecks, PendingLevelUps, CharacterCreation, type PendingCheck } from "./dnd";
import { selectFeedTarget, scrollFeedToEvent } from "./story-feed";
import { Chip, Emblem, Hint, Meter, ModalTitle, Portrait, Sigil, companionName, hash } from "./ui";

type Profile = {
  id: string;
  name: string;
  model: string;
  base_url?: string;
  has_key?: boolean;
  tools?: boolean;
  vision?: boolean | null;
  stream?: boolean;
  protocol?: "openai" | "anthropic" | "responses" | "gemini";
  timeout_seconds?: number;
  demo?: boolean;
  companion_id?: string | null;
};
type ModelRetryStatus = {
  status: "testing" | "waiting" | "retrying" | "success" | "failed";
  model?: string;
  retry_at?: string;
  error?: string;
  text?: string;
  route?: "primary" | "backup" | null;
  both_routes_failed?: boolean;
};
function retryTime(at: string) {
  return new Date(at).toLocaleTimeString([], {hour:"2-digit", minute:"2-digit", second:"2-digit"});
}
function modelRetryLabel(status: ModelRetryStatus) {
  if (status.status === "waiting" && status.retry_at) {
    const bothFailed = status.both_routes_failed ?? status.error?.startsWith("主备接口均未完成请求。");
    const failed = bothFailed ? "主、备接口均未连通" : "模型接口未连通";
    return `${failed} · ${retryTime(status.retry_at)} 自动重试`;
  }
  if (status.route === "backup") return "正在尝试备用接口";
  if (status.route === "primary") return "正在尝试主接口";
  return status.status === "testing" ? "正在测试" : "正在重试连接";
}
type Character = {
  portrait_occupation?: string;
  portrait_style?: "male" | "female";
  id: string;
  name: string;
  role: string;
  owner: string | null;
  owner_name?: string;
  can_manage_ai?: boolean;
  can_claim?: boolean;
  dnd?: any;
  coc?: Investigator;
  profile_id: string;
  companion_id?: string;
  mode: "human" | "ai";
  persona?: string;
  handoff?: string;
  control_version: number;
  hp: number;
  max_hp: number;
  ac: number;
  conditions: string[];
  can_control: boolean;
  table?: TableProfile;
};
type GameEvent = {
  seq: number;
  kind: string;
  operation?: string;
  text: string;
  actor: string;
  at: string;
  controller?: string;
  companion_id?: string;
  character_id?: string;
  check_id?: string;
  story_location?: {location?:string;plane?:string};
  round?: number;
  result?: {
    notation?: string; rolls?: unknown; total?: number; dc?: number; success?: boolean;
    original_rolls?: unknown;
    heroic_inspiration_reroll?: boolean;
    guidance_bonus?: number;
    pass_without_trace_bonus?: number;
    check_adjustments?: { name: string; roll: { total: number } }[];
  };
};
type SceneCheckpoint = {event_seq: number; scene_round: number; text: string};
type Room = {
  scene_art_key?:string;
  story_location?: {location?:string;plane?:string};
  story_preview?: boolean;
  table_rest?: TableRestState | null;
  story_power?: StoryPowerState | null;
  rule_windows?: any[];
  rule_entities?: any[];
  character_creation_ids?: string[];
  party_setup?: boolean;
  party_confirmed?: boolean;
  pending_checks?: PendingCheck[];
  unissued_check?: number;
  pending_level_ups?: string[];
  story_focus_actor_ids?: string[];
  story_expected_actor_ids?: string[];
  story_waiting_actor_ids?: string[];
  adventure?: { collection_id: string; title: string; edition: string };
  ruleset?: string;
  coc_current?: string;
  coc_catalog?: CocCatalog;
  coc_pending?: CocPending;
  coc_review?: boolean;
  coc_conflict?: CocConflict;
  coc_madness?: {id: string; name: string; status: string}[];
  rules_version?: string;
  world_clock?: {day: number; time: string; label: string} | null;
  combat?: any;
  pending_trade?: any;
  phase?: "story" | "battle" | "aftermath";
  id: string;
  name: string;
  premise: string;
  gm_notes?: string;
  dm_profile: string;
  characters: Character[];
  events: GameEvent[];
  busy: boolean;
  paused: boolean;
  round: number;
  error: string;
  activity: string;
  model_retries?: Record<string, ModelRetryStatus>;
  is_host: boolean;
  member_id: string;
  read_cursor: number;
  revision: number;
  initiative: { name: string; initiative: number }[];
};
type Boot = {
  authenticated: boolean;
  legacy_available?: boolean;
  account: { id: string; username: string; display_name: string } | null;
  member_id: string;
  is_owner: boolean;
  profiles: Profile[];
  rooms: {
    id: string;
    name: string;
    round: number;
    character?: { id: string; name: string; mode: string } | null;
    is_host?: boolean;
    ruleset?: string;
  }[];
};
type Ruleset = "dnd2024" | "coc7" | "freeform";
const RULESET_NAMES: Record<string, string> = {dnd2024: "D&D 2024", coc7: "CoC 7", freeform: "自由剧本"};
type Recap = {
  from: number;
  until: number;
  text: string;
  fallback: boolean;
  events: GameEvent[];
};
async function api(path: string, body?: unknown, method?: string) {
  const r = await fetch("/api" + path, {
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith("/auth/"))
      window.dispatchEvent(new Event("ember-session-expired"));
    let d;
    try {
      d = await r.json();
    } catch {
      d = { detail: "请求失败" };
    }
    throw Error(
      typeof d.detail === "string" ? d.detail : "输入内容无效，请检查后重试。",
    );
  }
  return r.json();
}
const profileLabel = (p: Profile[], id: string) =>
  p.find((x) => x.id === id)?.name || "未配置";
const time = (s: string) =>
  new Date(s).toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  });
const QUICK_DICE = ["d4", "d6", "d8", "d10", "d12", "d20", "d100"];
const PAGE_TITLES: Record<string, string> = {
  host: "主持操作",
  models: "模型与连接",
  new: "新建战役",
  join: "加入战役",
  handoff: "交给 AI",
  character: "添加队友",
  settings: "战役设置",
  sheet: "角色档案",
  recap: "前情提要",
  checkpoints: "剧情存档",
  rules: "规则书",
  combat: "战斗",
  chat: "桌外聊天",
  "story-history": "冒险记录",
  "story-party": "队伍与主持",
  "story-campaigns": "战役导航",
};
const submitKey =
  typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform)
    ? "⌘"
    : "Ctrl";

function Brand() {
  return (
    <>
      <span className="brand-mark">
        <Flame size={20} />
      </span>
      <span>
        余烬桌<small>EMBER TABLE</small>
      </span>
    </>
  );
}

function StoryFocusControl({characters, active, disabled, save}: {
  characters: Character[];
  active: string[];
  disabled: boolean;
  save: (ids: string[]) => Promise<boolean>;
}) {
  const [selection, setSelection] = useState(active);
  return <details className="table-inline-form">
    <summary>调整行动焦点</summary>
    <div className="table-choices">
      {characters.map((c) => <label key={c.id}>
        <input type="checkbox" checked={selection.includes(c.id)} disabled={disabled}
          onChange={(e) => setSelection(e.target.checked ? [...selection, c.id] : selection.filter((id) => id !== c.id))} />
        {c.name}
      </label>)}
    </div>
    <div className="host-row">
      <button type="button" disabled={disabled || !selection.length} onClick={() => void save(selection)}>指定回应角色</button>
      <button type="button" disabled={disabled || !active.length} onClick={() => void save([])}>恢复全队行动</button>
    </div>
  </details>;
}

export function App() {
  const [boot, setBoot] = useState<Boot | null>(null),
    [room, setRoom] = useState<Room | null>(null),
    [page, setPage] = useState(""),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false),
    [connected, setConnected] = useState(false),
    [selected, setSelected] = useState(""),
    [text, setText] = useState(""),
    [dice, setDice] = useState("d20"),
    [focus, setFocus] = useState<Character | null>(null),
    [recap, setRecap] = useState<Recap | null>(null),
    [loadingRecap, setLoadingRecap] = useState(false);
  const [ruleset, setRuleset] = useState<Ruleset>("dnd2024");
  const cocTheme = (room ? room.ruleset : ruleset) === "coc7";
  useEffect(() => {
    if (!cocTheme) return;
    document.documentElement.dataset.campaignTheme = "coc";
    return () => { delete document.documentElement.dataset.campaignTheme; };
  }, [cocTheme]);
  const [navOpen, setNavOpen] = useState(false),
    [inviteUrl, setInviteUrl] = useState("");
  // The story panel shows one channel at a time: the adventure itself or the side chat.
  const [channel, setChannel] = useState<"story" | "chat">("story");
  const channelRef = useRef(channel);
  channelRef.current = channel;
  const storyScroll = useRef(0);
  const chatSeen = useRef<{ roomId: string; seq: number } | null>(null);
  const storySeen = useRef<{ roomId: string; seq: number } | null>(null);
  const battleFocus = useRef({roomId:"",encounterId:"",active:false});
  const feed = useRef<HTMLDivElement>(null);
  const lastFeed = useRef<{
    roomId: string;
    seq: number;
    narrated: boolean;
  } | null>(null);
  const followFeed = useRef(true);
  const [unseenStory, setUnseenStory] = useState(false);
  const storyEvents = room?.events.filter(event => event.operation !== "exploration_ruling") ?? [];
  const preparingParty = !!room?.party_setup && !room.party_confirmed;
  const hasNarration =
    storyEvents.some((event) => event.kind === "narration");
  const latestStorySeq = storyEvents.at(-1)?.seq ?? 0;
  const pendingChecksById = new Map(room?.pending_checks?.map(check => [check.id, check]));
  const pendingCheckIds = new Set(pendingChecksById.keys());
  function jumpToLatest() {
    if (!room || !feed.current) return;
    const target = selectFeedTarget(storyEvents, null, pendingCheckIds);
    scrollFeedToEvent(feed.current, target?.seq ?? null);
    setUnseenStory(false);
  }
  useEffect(() => {
    if (page === "story-history") jumpToLatest();
  }, [page]);
  const apiRoot = room ? "/rooms/" + room.id : "";
  async function reloadBoot() {
    const b = await api("/bootstrap");
    if (typeof b.authenticated !== "boolean")
      throw Error(
        "后端仍是旧版本。请关闭原启动窗口，重新双击 start.command；仅刷新页面不够。",
      );
    setBoot(b);
    return b as Boot;
  }
  // The campaign the user is looking at (or heading to). Every response for a
  // campaign is checked against it, so a slow reply for the one they just left
  // can never pull the view back.
  const wanted = useRef<string | null>(null);
  function show(r: Room | null) {
    wanted.current = r?.id ?? null;
    const previous = battleFocus.current;
    const next = {roomId:r?.id || "",encounterId:r?.combat?.encounter_id || "",active:!!(r?.combat?.map && r.combat.active)};
    if (next.active && channelRef.current !== "chat" && (!previous.active || previous.roomId!==next.roomId || previous.encounterId!==next.encounterId)) setPage("combat");
    if (previous.active && !next.active && previous.roomId===next.roomId) setPage(page=>page==="combat" ? "" : page);
    battleFocus.current=next;
    setRoom(r);
    if (r) localStorage.setItem("ember-room", r.id);
  }
  /** Refresh a campaign; applied only if it is still the one on screen. */
  async function load(id: string) {
    const r = (await api("/rooms/" + id)) as Room;
    if (wanted.current === id) show(r);
    return r;
  }
  /** Navigate to a campaign. */
  async function enter(id: string) {
    const before = wanted.current;
    wanted.current = id;
    try {
      return await load(id);
    } catch (e) {
      if (wanted.current === id) wanted.current = before;
      throw e;
    }
  }
  async function enterWorkspace(b: Boot) {
    if (!b.authenticated) return;
    const code = new URLSearchParams(location.search).get("invite");
    if (code) {
      await join(code);
      history.replaceState({}, "", location.pathname);
    } else {
      const saved = localStorage.getItem("ember-room");
      if (saved && b.rooms.some((x) => x.id === saved)) await enter(saved);
      else if (b.rooms.length) await enter(b.rooms[0].id);
    }
  }
  async function signOut() {
    setPending(true);
    try {
      await api("/auth/logout", {});
      localStorage.setItem("ember-auth-change", requestId());
      show(null);
      setPage("");
      setText("");
      setSelected("");
      setFocus(null);
      setRecap(null);
      setError("");
      setNotice("");
      setInviteUrl("");
      setNavOpen(false);
      await reloadBoot();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(false);
    }
  }
  useEffect(() => {
    (async () => {
      try {
        await enterWorkspace(await reloadBoot());
      } catch (e) {
        setError((e as Error).message);
      }
    })();
  }, []);
  useEffect(() => {
    async function refreshIdentity() {
      try {
        const b = (await api("/bootstrap")) as Boot;
        if (!b.authenticated || b.member_id !== boot?.member_id) {
          show(null);
          setPage("");
          setText("");
          setFocus(null);
          setRecap(null);
          setSelected("");
        }
        setBoot(b);
      } catch {
        /* Preserve the login page during a temporary network failure. */
      }
    }
    const onStorage = (event: StorageEvent) => {
      if (event.key === "ember-auth-change") void refreshIdentity();
    };
    window.addEventListener("ember-session-expired", refreshIdentity);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("ember-session-expired", refreshIdentity);
      window.removeEventListener("storage", onStorage);
    };
  }, [boot?.member_id]);
  useEffect(() => {
    if (!room) return;
    setConnected(false);
    const es = new EventSource("/api/rooms/" + room.id + "/stream");
    es.onopen = () => setConnected(true);
    es.onmessage = () => {
      load(room.id).catch((e) => setError(e.message));
    };
    es.onerror = () => setConnected(false);
    es.addEventListener("deleted", () => {
      es.close();
      if (wanted.current === room.id) {
        show(null);
        setPage("");
        setFocus(null);
        setNotice("该战役已被房主删除。");
      }
      if (localStorage.getItem("ember-room") === room.id)
        localStorage.setItem("ember-room", "");
      reloadBoot().catch((error) => setError(error.message));
    });
    return () => es.close();
  }, [room?.id]);
  useEffect(() => {
    if (!room) return;
    const candidates = room.characters.filter(
      (c) => c.can_control && c.mode === "human",
    );
    if (!candidates.some((c) => c.id === selected))
      setSelected(candidates[0]?.id || "");
  }, [room?.characters.map((c) => c.id + c.mode + c.can_control).join()]);
  useEffect(() => {
    if (!room) {
      // Re-entering a campaign from the lobby starts at the latest scene again.
      lastFeed.current = null;
      return;
    }
    if (!feed.current) {
      if (lastFeed.current?.roomId === room.id && latestStorySeq > lastFeed.current.seq) setUnseenStory(true);
      lastFeed.current = {roomId:room.id,seq:latestStorySeq,narrated:hasNarration};
      return;
    }
    const previous =
      lastFeed.current?.roomId === room.id ? lastFeed.current : null;
    const target = selectFeedTarget(storyEvents, previous?.seq ?? null, pendingCheckIds);
    const firstNarration = hasNarration && !previous?.narrated;
    if (!previous || firstNarration || followFeed.current) {
      if (target) scrollFeedToEvent(feed.current, target.seq);
      else if (!previous) scrollFeedToEvent(feed.current, null);
      setUnseenStory(false);
    } else if (target) {
      setUnseenStory(true);
    }
    lastFeed.current = {
      roomId: room.id,
      seq: latestStorySeq,
      narrated: hasNarration,
    };
  }, [room?.id, latestStorySeq, page]);
  // Confirmations fade on their own; errors stay until dismissed.
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 6000);
    return () => clearTimeout(timer);
  }, [notice]);
  function closePanel() {
    setPage("");
    setFocus(null);
  }
  useEffect(() => {
    if (!page && !inviteUrl && !navOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      if (inviteUrl) setInviteUrl("");
      else if (page) closePanel();
      else setNavOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [page, inviteUrl, navOpen]);
  async function act(fn: () => Promise<unknown>) {
    if (pending) return false;
    setPending(true);
    setError("");
    try {
      await fn();
      if (room) await load(room.id);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setPending(false);
    }
  }
  async function join(code: string) {
    const r = await api("/join", { code });
    await reloadBoot();
    await enter(r.room_id);
    setPage("");
  }
  async function submit(interrupt = false) {
    if (!room || room.coc_pending || (room.coc_current && selected !== room.coc_current) || !text.trim() || !selected || room.combat?.active || room.phase === "battle" || room.table_rest?.vote || room.story_power || room.phase === "aftermath" || (room.pending_trade?.status === "open" || !!room.pending_level_ups?.length)) return;
    const c = room.characters.find((c) => c.id === selected)!;
    await act(async () => {
      const result = await api(apiRoot + "/actions", {
        character_id: c.id,
        text,
        version: c.control_version,
        request_id: requestId(),
        scene_round: room.round,
        interrupt,
      });
      setText("");
      setNotice(result.advanced ? "行动已收齐，正在自动推进。" : interrupt ? "插话已提交。" : "行动已提交。");
    });
  }
  async function forkScene(eventSeq: number, request_id: string) {
    await act(async () => {
      const result = await api(apiRoot + "/checkpoints/" + eventSeq + "/branch", {request_id});
      if (wanted.current !== room?.id) return;
      await enter(result.room_id);
      setPage("");
      setText("");
      setSelected("");
      setFocus(null);
      setRecap(null);
      setChannel("story");
      setNotice("已进入新分支，可以重新选择行动。");
      await reloadBoot();
    });
  }
  async function showRecap() {
    if (!room) return;
    setPage("recap");
    setRecap(null);
    setLoadingRecap(true);
    try {
      setRecap(await api(apiRoot + "/recap", {}));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoadingRecap(false);
    }
  }
  async function control(
    c: Character,
    mode: string,
    handoff = "",
    profile_id?: string,
  ) {
    const ok = await act(() =>
      api(apiRoot + "/control/" + c.id, {
        mode,
        version: c.control_version,
        handoff,
        profile_id,
      }),
    );
    if (ok) {
      setFocus(null);
      setPage("");
    }
  }
  async function invite(c: Character) {
    await act(async () => {
      const data = await api(apiRoot + "/invites/" + c.id, {});
      const url = new URL(location.href);
      url.search = "";
      url.searchParams.set("invite", data.code);
      setNotice("已为 " + c.name + " 生成一次性邀请链接。");
      setInviteUrl(url.toString());
    });
  }
  function openRoom(id: string) {
    setNavOpen(false);
    if (id === wanted.current) return;
    setError("");
    enter(id).catch((e) => setError((e as Error).message));
  }
  function goLobby() {
    setNavOpen(false);
    if (room?.ruleset === "coc7" || room?.ruleset === "freeform" || room?.ruleset === "dnd2024") {
      setRuleset(room.ruleset);
    }
    show(null);
  }
  function openPage(name: string) {
    setNavOpen(false);
    setPage(name);
  }
  const me =
    room?.characters.filter((c) => c.can_control && c.mode === "human") || [];
  const chat = useCompanionChat(room?.id, room?.revision);
  // A different campaign opens on its story; unread markers start from what is already there.
  useEffect(() => { setChannel("story"); }, [room?.id]);
  useEffect(() => {
    if (!room || !chat.channel) return;
    if (chatSeen.current?.roomId !== room.id || channel === "chat")
      chatSeen.current = { roomId: room.id, seq: chat.lastSeq };
  }, [room?.id, chat.lastSeq, !!chat.channel, channel]);
  useEffect(() => {
    if (!room) return;
    if (storySeen.current?.roomId !== room.id || channel === "story")
      storySeen.current = { roomId: room.id, seq: latestStorySeq };
  }, [room?.id, latestStorySeq, channel]);
  function switchChannel(next: "story" | "chat") {
    if (next === channel) return;
    if (channel === "story" && feed.current) storyScroll.current = feed.current.scrollTop;
    // Decide before rendering: with new story the feed effect jumps to it instead.
    const fresh = storySeen.current?.seq !== latestStorySeq;
    setChannel(next);
    if (next === "story" && !fresh)
      requestAnimationFrame(() => {
        if (feed.current) feed.current.scrollTop = storyScroll.current;
      });
  }
  if (!boot)
    return (
      <div className="auth-shell loading-shell">
        <span className="brand-mark">
          <Flame size={20} />
        </span>
        {error ? (
          <p className="inline-error" role="alert">
            {error}
          </p>
        ) : (
          <LoaderCircle className="spin" size={18} />
        )}
      </div>
    );
  if (!boot.authenticated)
    return (
      <AuthScreen
        legacy={!!boot.legacy_available}
        onAuthenticated={async () => {
          setError("");
          localStorage.setItem("ember-auth-change", requestId());
          await enterWorkspace(await reloadBoot());
        }}
      />
    );
  const profiles = boot.profiles || [];
  const unread = room
    ? room.events.filter((e) => e.seq > room.read_cursor).length
    : 0;
  const acted = new Set(
    room?.events
      .filter((e) => e.kind === "action" && e.round === room.round)
      .map((e) => e.character_id),
  );
  const humans = room?.characters.filter((c) => c.mode === "human") || [];
  const focusIds = room?.story_focus_actor_ids ?? [];
  const focused = room?.characters.filter((c) => focusIds.includes(c.id)) ?? [];
  const focusNames = focused.map((c) => c.name).join("、");
  const offFocus = focused.length > 0 && !focusIds.includes(selected);
  const expectedHumans = room?.story_expected_actor_ids
    ? humans.filter(c => room.story_expected_actor_ids?.includes(c.id))
    : focused.length ? humans.filter(c => focusIds.includes(c.id)) : humans;
  const powerResponded = new Set(room?.events
    .filter((e) => e.kind === "narration" && e.operation === "story_power" && e.round === room.round)
    .map((e) => e.character_id));
  const responded = (c: Character) => room?.story_waiting_actor_ids
    ? !room.story_waiting_actor_ids.includes(c.id)
    : acted.has(c.id) || (focused.length > 0 && powerResponded.has(c.id));
  const waitingForFocus = focused.length > 0 && expectedHumans.some((c) => !responded(c));
  const isCoc = room?.ruleset === "coc7";
  const isDnd = room ? room.ruleset !== "coc7" && room.ruleset !== "freeform" : ruleset === "dnd2024";
  const cocWaiting = isCoc && room?.characters.some(c => !c.coc?.configured);
  const cocTurnActor = room?.characters.find(c => c.id === room.coc_current);
  const cocWaitingForAction = !!cocTurnActor && cocTurnActor.mode === "human" && !acted.has(cocTurnActor.id);
  const cocSend = (suffix: string, body: object, method?: string) => act(() => api(apiRoot + suffix, body, method));
  const tableBusy = !!(room?.table_rest?.vote || room?.story_power);
  const tableActor = room?.characters.find((c) => c.id === selected)
    ?? room?.characters.find((c) => c.can_control)
    ?? room?.characters.find((c) => c.can_manage_ai);
  const tableSend = (path: string, body: object) =>
    act(() => api(apiRoot + "/table" + path, { ...body, request_id: requestId() }));
  const windowOpen = !!room && hasNarration && !room.busy && !room.paused && !tableBusy;
  const modelRetries = Object.values(room?.model_retries ?? {});
  const phase = !room
    ? null
    : room.paused
      ? { tone: "warn", label: "已暂停" }
      : room.busy
        ? { tone: "busy", label: hasNarration ? "本轮处理中" : "DM 开场中" }
        : room.phase === "battle" || room.combat?.active
          ? { tone: "danger", label: room.combat?.active ? "战斗 · 第 " + room.combat.round + " 轮" : "战斗" }
          : tableBusy
            ? { tone: "warn", label: room.story_power ? "剧情能力待处理" : "等待休息确认" }
          : hasNarration
            ? { tone: "ok", label: "可以行动" }
            : { tone: "idle", label: "等待开场" };
  const phaseIcon = !phase ? null : phase.tone === "busy" ? (
    <LoaderCircle size={12} className="spin" />
  ) : phase.tone === "warn" ? (
    <Pause size={11} />
  ) : (
    <span className="dot" />
  );
  const dmName = room ? profileLabel(profiles, room.dm_profile) : "";
  const live = (focus && room?.characters.find((c) => c.id === focus.id)) || focus;
  let shownRound = 0;
  const campaignNavigation = (
    <aside className={room ? "story-campaign-menu" : "sidebar"}>
        <button className="brand" onClick={()=>{closePanel();goLobby();}}>
          <Brand />
        </button>
        <button
          className={"side-link " + (!room ? "active" : "")}
          onClick={()=>{closePanel();goLobby();}}
        >
          <Compass size={16} />
          战役大厅
        </button>
        <div className="side-section">
          战役
          {boot.rooms.length > 0 && (
            <span className="count">{boot.rooms.length}</span>
          )}
          <button
            className="icon-button"
            title="加入战役"
            aria-label="加入战役"
            onClick={() => openPage("join")}
          >
            <Link size={14} />
          </button>
        </div>
        <div className="room-list">
          {boot.rooms.map((r) => (
            <button
              key={r.id}
              className={"room-link " + (room?.id === r.id ? "active" : "")}
              onClick={() => {closePanel();openRoom(r.id);}}
            >
              <Emblem seed={r.id} size="sm" />
              <span>
                {r.name}
                <small>
                  {r.is_host && <Crown size={10} />}
                  {r.character ? r.character.name : "主持管理"} · 第 {r.round}{" "}
                  幕
                </small>
              </span>
            </button>
          ))}
        </div>
        <button className="new-side" onClick={() => openPage("new")}>
          <Plus size={15} /> 新建战役
        </button>
        <div className="side-bottom">
          {boot.is_owner && (
            <button className="side-link" onClick={() => openPage("models")}>
              <Cpu size={16} />
              模型与连接
            </button>
          )}
          <div className="version">
            <span className="ornament" aria-hidden="true" />
            v0.2
          </div>
        </div>
      </aside>
  );
  const partyMenu = room && (
    <aside className="party-panel story-party-menu">
                <div className="party-scroll">
                  <div className="panel-heading">
                    <h2>
                      <Users size={15} />
                      队伍
                      <span className="count">{room.characters.length}</span>
                    </h2>
                    {room.is_host && (
                      <button
                        className="text-button"
                        onClick={() => setPage("character")}
                      >
                        <UserPlus size={14} />
                        添加队友
                      </button>
                    )}
                  </div>
                  <div className="dm-card">
                    <div className="dm-icon">
                      <Sparkles size={18} />
                    </div>
                    <div>
                      <strong>
                        {isCoc ? "守秘人" : "地下城主"} <span>{isCoc ? "KP" : "DM"}</span>
                      </strong>
                      <small>{dmName}</small>
                    </div>
                  </div>
                  <div className="party-cards">
                    {room.characters.map((c, i) => (
                      <div
                        className={
                          "character-card" + (c.can_control ? " mine" : "")
                        }
                        key={c.id}
                      >
                        <div className="character-line">
                          <Portrait
                            name={c.name}
                            index={i}
                            classId={c.dnd?.class_id}
                            companionId={c.companion_id}
                            human={c.mode === "human"}
                          />
                          <div className="character-name">
                            <strong>{c.name}</strong>
                            <small>{c.role}{c.mode === "ai" && companionName(c.companion_id) && ` · 由 ${companionName(c.companion_id)} 饰演`}</small>
                          </div>
                          <span className={"controller " + c.mode}>
                            {c.mode === "ai" ? (
                              <Bot size={12} />
                            ) : (
                              <UserRound size={12} />
                            )}
                            {c.mode === "ai" ? "AI 托管" : "真人"}
                          </span>
                        </div>
                        <div className="hp-row">
                          <Heart size={12} />
                          <Meter value={c.hp} max={c.max_hp} />
                          <strong>
                            {c.hp}
                            <span> / {c.max_hp}</span>
                          </strong>
                          {isDnd && <span className="ac" title="护甲等级">
                            <Shield size={12} />
                            {c.ac}
                          </span>}
                        </div>
                        {c.coc?.configured && typeof c.coc.san === "number" && (
                          <div className="hp-row san-row">
                            <span>SAN</span>
                            <Meter value={c.coc.san} max={99 - (c.coc.skills?.mythos ?? 0)} />
                            <strong>{c.coc.san}<span> / {99 - (c.coc.skills?.mythos ?? 0)}</span></strong>
                          </div>
                        )}
                        {c.conditions.length > 0 && (
                          <div className="conditions">
                            {c.conditions.map((x) => (
                              <span key={x}>{x}</span>
                            ))}
                          </div>
                        )}
                        <div className="char-stats">
                          <span className="ownership-label">
                            {c.can_control
                              ? "你的固定角色"
                              : c.owner
                                ? (c.owner_name || "其他玩家") + "的角色"
                                : "未绑定 · AI 同行者"}
                          </span>
                          {c.mode === "ai" ? (
                            <span className="model" title="角色模型">
                              <Cpu size={11} />
                              {profileLabel(profiles, c.profile_id)}
                            </span>
                          ) : acted.has(c.id) ? (
                            <span className="turn-state done">
                              <Check size={11} />
                              已行动
                            </span>
                          ) : (
                            windowOpen && (
                              <span className="turn-state">待行动</span>
                            )
                          )}
                        </div>
                        <div className="char-buttons">
                          <button
                            onClick={() => {
                              setFocus(c);
                              setPage("sheet");
                            }}
                          >
                            <ScrollText size={13} />
                            角色档案
                          </button>
                          {c.can_claim && (
                            <button onClick={() => control(c, "human")}>
                              <UserPlus size={13} />
                              绑定为我的角色
                            </button>
                          )}
                          {c.can_manage_ai && (
                            <button
                              onClick={() => {
                                setFocus(c);
                                setPage("handoff");
                              }}
                            >
                              <Bot size={13} />
                              调整 AI
                            </button>
                          )}
                          {c.can_control && (
                            <button
                              onClick={() =>
                                c.mode === "ai"
                                  ? control(c, "human")
                                  : (setFocus(c), setPage("handoff"))
                              }
                            >
                              {c.mode === "ai" ? (
                                <UserRound size={13} />
                              ) : (
                                <Bot size={13} />
                              )}
                              {c.mode === "ai" ? "接管角色" : "交给 AI"}
                            </button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="tool-list">
                    {isCoc && room.is_host && room.adventure && <button className="tool-button" onClick={() => setPage("adventure-library")}>
                      <BookOpen size={17} /><span><strong>模组资料</strong><small>{room.adventure.title}</small></span><ChevronRight size={15} />
                    </button>}
                    {isDnd && <DndCampaign
                      room={room}
                      onChange={() => load(room.id)}
                      onCombat={() => setPage("combat")}
                      onReference={() => setPage("rules")}
                    />}
                    <button className="tool-button" onClick={showRecap}>
                      <ScrollText size={17} />
                      <span>
                        <strong>前情提要</strong>
                      </span>
                      {unread > 0 && (
                        <b className="count" title="上次确认已读后的新记录">
                          {unread}
                        </b>
                      )}
                      <ChevronRight size={15} />
                    </button>
                  </div>
                </div>
                {room.is_host && (
                  <div className="host-controls">
                    <div className="deck-head">
                      <Crown size={13} />
                      {isCoc ? "守秘人" : "主持"}
                      {hasNarration && expectedHumans.length > 0 && (
                        <span
                          className="turn-progress"
                          title="本幕已提交行动的真人角色"
                        >
                          {expectedHumans.map((c) => (
                            <i
                              key={c.id}
                              className={responded(c) ? "done" : ""}
                              title={c.name}
                            />
                          ))}
                          {expectedHumans.filter(responded).length} /{" "}
                          {expectedHumans.length}
                        </span>
                      )}
                    </div>
                    {hasNarration && (room.busy || expectedHumans.some(c=>!responded(c))) && !room.error && room.phase !== "aftermath" && !room.coc_review ? (
                      <p className="story-auto-progress" role="status">
                        {room.busy ? "正在自动推进剧情…" : "待回应角色行动提交后，剧情会自动推进。"}
                      </p>
                    ) : <button
                      className="primary full"
                      disabled={
                        pending ||
                        room.busy ||
                        room.paused ||
                        room.combat?.active || room.phase === "battle" || tableBusy ||
                        !!(room.party_setup && !room.party_confirmed) ||
                        !!cocWaiting || (!!room.coc_pending && !room.coc_review) || ((cocWaitingForAction || waitingForFocus) && !room.error) || !!room.pending_checks?.length || (room.pending_trade?.status === "open" || !!room.pending_level_ups?.length)
                        || !!room.character_creation_ids?.length
                      }
                      onClick={() => act(() => api(apiRoot + "/turn", {}))}
                    >
                      {room.busy ? (
                        <LoaderCircle className="spin" size={16} />
                      ) : (
                        <Play size={16} />
                      )}
                      {room.phase === "aftermath"
                        ? "重试战后叙述"
                        : room.error
                        ? "重试 / 继续"
                        : cocWaitingForAction ? `等待 ${cocTurnActor?.name} 行动` : waitingForFocus
                        ? `等待 ${expectedHumans.filter((c) => !responded(c)).map((c) => c.name).join("、")} 行动` : hasNarration
                          ? "推进剧情"
                          : "生成开场"}
                    </button>}
                    {isDnd && hasNarration && room.phase === "story" && <StoryFocusControl
                      key={`${room.id}:${room.round}:${focusIds.join(",")}`}
                      characters={room.characters.filter((c) => c.hp > 0)}
                      active={focusIds}
                      disabled={pending || room.busy || room.paused || tableBusy || !!room.pending_checks?.length}
                      save={(actor_ids) => act(() => api(apiRoot + "/story-focus", {scene_round: room.round, actor_ids}, "PUT"))}
                    />}
                    <div className="host-row">
                      {(isDnd || isCoc) && <button onClick={() => setPage("host")}>主持操作</button>}
                      <button
                        onClick={() => act(() => api(apiRoot + "/pause", {}))}
                        disabled={pending}
                      >
                        {room.paused ? <Play size={14} /> : <Pause size={14} />}
                        {room.paused ? "恢复" : "暂停"}
                      </button>
                      <a href={"/api" + apiRoot + "/export"} download>
                        <Download size={14} />
                        导出存档
                      </a>
                    </div>
                    {room.initiative.length > 0 && (
                      <div className="initiative">
                        {room.initiative.map((c) => (
                          <span key={c.name}>
                            {c.name} <b>{c.initiative}</b>
                          </span>
                        ))}
                      </div>
                    )}
                    {room.error && <p className="inline-error">{room.error}</p>}
                  </div>
                )}
              </aside>
  );
  const storyHistory = room && (
    <div className="feed-wrap">
                  <div
                    className="story-feed"
                    ref={feed}
                    onScroll={() => {
                      if (!feed.current) return;
                      const { scrollHeight, scrollTop, clientHeight } =
                        feed.current;
                      followFeed.current =
                        scrollHeight - scrollTop - clientHeight < 48;
                    }}
                  >
                    <details
                      className="campaign-background"
                      open={!hasNarration}
                    >
                      <summary>
                        <Feather size={14} />
                        战役背景
                        <ChevronDown size={14} />
                      </summary>
                      <p>{room.premise}</p>
                    </details>
                    {storyEvents.map((e) => {
                      const opens = !!e.round && e.round > shownRound;
                      if (opens) shownRound = e.round!;
                      const check = e.kind === "check_request" && e.check_id
                        ? pendingChecksById.get(e.check_id)
                        : undefined;
                      return (
                        <Fragment key={e.seq}>
                          {opens && (
                            <div className="round-divider">
                              <span>第 {e.round} 幕</span>
                            </div>
                          )}
                          {check
                            ? <PendingChecks room={room} checks={[check]} event={e} onChange={() => load(room.id)} />
                            : <EventView event={e} party={room.characters} />}
                        </Fragment>
                      );
                    })}
                    {room.busy && (
                      <div className="thinking">
                        <span className="typing" aria-hidden="true">
                          <i />
                          <i />
                          <i />
                        </span>
                        <span>{modelRetries.some(retry => retry.status === "waiting")
                          ? "等待模型恢复，每 5 分钟重试一次" : (room.activity || "DM 正在回应") + "…"}</span>
                      </div>
                    )}
                  </div>
                </div>
  );

  return (
    <div className={"app-shell" + (room ? " story-workspace" : "") + (navOpen ? " nav-open" : "") + (cocTheme ? " coc-theme" : "")}>
      {!room && campaignNavigation}
      {navOpen && (
        <div className="nav-backdrop" onClick={() => setNavOpen(false)} />
      )}
      <div className="main-shell">
        <header className="topbar">
          <button
            className="icon-button nav-toggle"
            aria-label="打开导航"
            onClick={() => room ? setPage("story-campaigns") : setNavOpen(true)}
          >
            <Menu size={18} />
          </button>
          <nav className="breadcrumb" aria-label="位置">
            {room ? (
              <>
                <button onClick={goLobby}>战役大厅</button>
                <ChevronRight size={13} />
                <strong>{room.name}</strong>
              </>
            ) : (
              <strong>战役大厅</strong>
            )}
          </nav>
          <div className="top-actions">
            {room && <>
              <button className="story-top-button" onClick={()=>setPage("story-campaigns")}><Compass size={15}/>战役</button>
              <button className="story-top-button" onClick={()=>setPage("story-history")}><BookOpen size={15}/>记录{unseenStory && <span className="badge-dot"/>}</button>
              <button className="story-top-button" onClick={()=>setPage("story-party")}><Users size={15}/>{room.is_host?"队伍与主持":"队伍"}</button>
            </>}
            {room && (
              <span
                className={"connection " + (connected ? "" : "disconnected")}
              >
                <span className="dot" />
                {connected ? "已连接" : "重连中"}
              </span>
            )}
            {isDnd && <button
              className="rules-top-button"
              title="D&D 2024 规则书"
              onClick={() => setPage("rules")}
            >
              <BookOpen size={15} />
              <span>规则书</span>
            </button>}
            {room && (
              <>
                <button
                  className="icon-button"
                  title="前情提要"
                  onClick={showRecap}
                >
                  <ScrollText size={17} />
                  {unread > 0 && <i className="badge-dot" />}
                </button>
                {room.is_host && (
                  <button
                    className="icon-button"
                    title="战役设置"
                    onClick={() => setPage("settings")}
                  >
                    <Settings size={17} />
                  </button>
                )}
              </>
            )}
            <div className="account-menu">
              <span className="local-avatar">
                {boot.account?.display_name.slice(0, 1)}
              </span>
              <span className="account-name">{boot.account?.display_name}</span>
              <small className="account-role">
                {room?.is_host
                  ? "本团主持"
                  : room
                    ? "本团玩家"
                    : boot.is_owner
                      ? "服务器管理员"
                      : "已登录"}
              </small>
              <button
                className="icon-button"
                disabled={pending}
                aria-label="退出登录"
                title="退出登录（不会自动托管，请先将角色交给 AI）"
                onClick={signOut}
              >
                <LogOut size={15} />
              </button>
            </div>
          </div>
        </header>
        {(error || notice) && (
          <div className="toasts">
            {error && (
              <div className="banner error" role="alert">
                <TriangleAlert size={16} />
                <span>{error}</span>
                <button aria-label="关闭错误" onClick={() => setError("")}>
                  <X size={15} />
                </button>
              </div>
            )}
            {notice && (
              <div className="banner notice" role="status">
                <CircleCheck size={16} />
                <span>{notice}</span>
                <button aria-label="关闭提示" onClick={() => setNotice("")}>
                  <X size={15} />
                </button>
              </div>
            )}
          </div>
        )}
        {!room ? (
          <main className="lobby">
            {boot.rooms.length > 0 && (
              <div className="lobby-art">
                <MapArt />
              </div>
            )}
            <div className="lobby-inner">
              <header className="page-head">
                <h1>
                  战役大厅
                  {boot.rooms.length > 0 && (
                    <span className="count">{boot.rooms.length}</span>
                  )}
                </h1>
                <div className="page-actions">
                  <button className="secondary" onClick={() => setPage("join")}>
                    <Link size={15} />
                    加入战役
                  </button>
                  <button className="primary" onClick={() => setPage("new")}>
                    <Plus size={16} />
                    新建战役
                  </button>
                </div>
              </header>
              <nav className="ruleset-switch" aria-label="战役规则集">
                {Object.entries(RULESET_NAMES).map(([key, label]) => <button key={key} className={key === ruleset ? "primary" : "secondary"}
                  aria-pressed={key === ruleset} onClick={() => setRuleset(key as Ruleset)}>{label}</button>)}
              </nav>
              {boot.rooms.some(r => (r.ruleset || "dnd2024") === ruleset) ? (
                <div className="campaign-grid">
                  {boot.rooms.filter(r => (r.ruleset || "dnd2024") === ruleset).map((r) => (
                    <button
                      key={r.id}
                      className={"campaign-card tone-" + (hash(r.id) % 5)}
                      onClick={() => openRoom(r.id)}
                    >
                      <span className="card-art">
                        <Sigil seed={r.id} />
                        <b>
                          <small>第</small>
                          {r.round}
                          <small>幕</small>
                        </b>
                      </span>
                      <strong>{r.name}</strong>
                      <span className="card-meta">
                        <Chip
                          tone={r.is_host ? "gold" : ""}
                          icon={
                            r.is_host ? (
                              <Crown size={11} />
                            ) : (
                              <UserRound size={11} />
                            )
                          }
                        >
                          {r.is_host ? "主持" : "玩家"}
                        </Chip>
                        {r.character && (
                          <Chip
                            tone={r.character.mode === "ai" ? "ai" : ""}
                            icon={
                              r.character.mode === "ai" ? (
                                <Bot size={11} />
                              ) : (
                                <Drama size={11} />
                              )
                            }
                            title={
                              r.character.mode === "ai"
                                ? "你的角色 · AI 托管中"
                                : "你的角色"
                            }
                          >
                            {r.character.name}
                          </Chip>
                        )}
                        <ArrowRight size={15} />
                      </span>
                    </button>
                  ))}
                  <button
                    className="campaign-card new"
                    onClick={() => setPage("new")}
                    aria-label="新建一场战役"
                  >
                    <Plus size={22} />
                  </button>
                </div>
              ) : (
                <div className="empty-state">
                  <MapArt />
                  <h2>还没有战役</h2>
                  <p>新建时可选「离线演示」，无需 API Key。</p>
                </div>
              )}
            </div>
          </main>
        ) : (
          <>
            <section className="campaign-heading">
              <Emblem seed={room.id} size="lg" />
              <div className="campaign-title">
                <h1>{room.name}</h1>
                <div className="chips">
                  <Chip tone="gold" icon={<Flame size={11} />}>
                    {RULESET_NAMES[room.ruleset || ""] || "D&D 旧版规则"}
                  </Chip>
                  {dmName === "离线演示" ? (
                    <Chip
                      tone="warn"
                      icon={<TriangleAlert size={11} />}
                      title="固定叙事，不调用外部模型"
                    >
                      离线演示 · 非真实模型
                    </Chip>
                  ) : (
                    <Chip icon={<Sparkles size={11} />} title="主持模型">
                      {dmName}
                    </Chip>
                  )}
                  {phase && (
                    <Chip tone={phase.tone} icon={phaseIcon}>
                      {phase.label}
                    </Chip>
                  )}
                  {room.world_clock && (
                    <Chip tone="world-clock" icon={<Hourglass size={11} />} title="游戏内时刻">
                      世界时间 · {room.world_clock.label}
                    </Chip>
                  )}
                  {modelRetries.map((retry, index) => (
                    <Chip key={index} tone="warn" title={retry.error}>
                      {retry.model} · {modelRetryLabel(retry)}
                    </Chip>
                  ))}
                </div>
              </div>
              <div className="round-badge" title="当前幕数">
                <span>第</span>
                <strong>{String(room.round).padStart(2, "0")}</strong>
                <span>幕</span>
              </div>
            </section>
            {isCoc && room.coc_conflict && <section className="coc-panel coc-turn" role="status">
              <strong>{room.coc_conflict.kind === "chase" ? "追逐" : "冲突"} · 第 {room.coc_conflict.turn} 轮</strong>
              <span>当前行动：{room.characters.find(c => c.id === room.coc_current)?.name}</span>
              <span>DEX 顺序：{room.coc_conflict.order.map(id => room.characters.find(c => c.id === id)?.name).join(" → ")}</span>
            </section>}
            {isCoc && <CocCheck key={room.coc_pending?.can_answer ? room.coc_pending.id : "waiting"} check={room.coc_pending} disabled={pending || room.busy || room.paused} send={cocSend} />}
            {isDnd && <StoryRolls key={room.id} events={storyEvents}
              pendingKey={room.rule_windows?.[0]?.id ?? (room.pending_checks?.length
                ? room.pending_checks.map(c=>c.id).join(",") : String(room.unissued_check))}>
              {room.rule_windows?.[0]?.check_id
                ? <RuleDecisions key={room.rule_windows[0].id} room={room} onChange={() => load(room.id)} />
                : room.pending_checks?.length ? <PendingChecks room={room} checks={room.pending_checks} onChange={() => load(room.id)} />
                : room.unissued_check && <div className="rule-form-row">
                    <span>旁白提到了检定，尚无掷骰请求。</span>
                    <button className="primary" disabled={pending || room.busy || room.paused}
                      onClick={()=>tableSend("/review-check",{seq:room.unissued_check})}>请 DM 补发检定</button>
                  </div>}
            </StoryRolls>}
            <div className="game-grid mobile-story">
              <main className="story-panel">
                {!room.rule_windows?.[0]?.check_id && (
                  <RuleDecisions key={room.rule_windows?.[0]?.id} room={room} onChange={() => load(room.id)} />
                )}
                <RuleState room={room} onChange={() => load(room.id)} />
                {channel === "chat" && <div className="panel-heading">
                  <h2><MessageCircle size={15} />桌外聊天 <span className="count">{chat.history.length}</span></h2>
                  <ChatGuests chat={chat} />
                </div>}
                {channel === "chat" && <ChatLog chat={chat} />}
                {channel === "story" && <PendingLevelUps room={room} onChange={() => load(room.id)} />}
                {preparingParty && (
                  <div className="story-preparation" aria-label="开场准备">
                    <PartyPreparation room={room} onChange={() => load(room.id)} />
                  </div>
                )}
                {channel === "story" && <>
                  {isCoc && cocWaiting && <section className="coc-panel">
                    <h3>等待调查员建卡</h3>
                    {room.characters.filter(c => !c.coc?.configured).map(c => <button className="secondary" key={c.id} onClick={() => {setFocus(c); setPage("sheet");}}>{c.name} · 角色卡</button>)}
                  </section>}
                  {!preparingParty && !hasNarration && !room.busy && (
                    <div className="feed-empty story-opening">
                      <Hourglass size={20} />
                      {room.is_host ? (
                        <button
                          className="primary"
                          disabled={pending || room.paused || tableBusy || !!cocWaiting || (!!room.coc_pending && !room.coc_review) || !!room.pending_checks?.length || !!room.character_creation_ids?.length || !!room.pending_level_ups?.length}
                          onClick={() => act(() => api(apiRoot + "/turn", {}))}
                        >
                          <Play size={15} />
                          {room.error ? "重试开场" : "生成开场"}
                        </button>
                      ) : <span>等待主持者生成开场</span>}
                    </div>
                  )}
                  <StoryStage key={room.id} room={room} events={storyEvents} onHistory={() => setPage("story-history")} renderText={renderEmphasis} />
                  {room.busy && <p className="story-stage-status" role="status">{modelRetries.some(retry => retry.status === "waiting")
                    ? "等待模型恢复，每 5 分钟重试一次" : (room.activity || "DM 正在回应") + "…"}</p>}
                  {room.error && !room.busy && <p className="inline-error" role="alert">{room.error}</p>}
                </>}
                <nav className="channel-tabs" role="tablist" aria-label="频道">
                  <button role="tab" aria-selected={channel === "story"} className={channel === "story" ? "active" : ""} onClick={() => switchChannel("story")}>
                    <BookOpen size={14} />剧情
                    {channel !== "story" && storySeen.current?.roomId === room.id && latestStorySeq > storySeen.current.seq && <i className="channel-dot" aria-label="有新剧情" />}
                  </button>
                  <button role="tab" aria-selected={channel === "chat"} className={channel === "chat" ? "active" : ""} onClick={() => switchChannel("chat")}>
                    <MessageCircle size={14} />桌外聊天
                    {channel !== "chat" && chatSeen.current?.roomId === room.id && chat.lastSeq > chatSeen.current.seq &&
                      <b className="channel-count" aria-label="未读消息">{chat.history.filter(m => m.seq > chatSeen.current!.seq).length}</b>}
                    {channel !== "chat" && chat.channel?.busy && <span className="typing" aria-hidden="true"><i /><i /><i /></span>}
                  </button>
                </nav>
                {channel === "chat" && <ChatComposer chat={chat} submitKey={submitKey} />}
                <div className="composer" hidden={channel !== "story"}>
                  <div className="composer-top">
                    <div className="character-tabs">
                      {me.map((c) => (
                        <button
                          key={c.id}
                          className={selected === c.id ? "selected" : ""}
                          data-initial={c.name.slice(0, 1)}
                          onClick={() => setSelected(c.id)}
                        >
                          {c.name}
                        </button>
                      ))}
                      {!me.length && (
                        <span className="muted">
                          接管一位角色后即可提交行动
                        </span>
                      )}
                    </div>
                    {phase && (
                      <span className={"phase " + phase.tone}>
                        {phaseIcon}
                        {phase.label}
                      </span>
                    )}
                  </div>
                  {focused.length > 0 && <p className="rule-note" role="status">
                    本次由 {focusNames} 回应。{offFocus && " 如需介入，可以主动插话。"}
                  </p>}
                  <textarea
                    aria-label="角色行动"
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    disabled={
                      !selected || !!room.coc_pending || (!!room.coc_current && selected !== room.coc_current) || !hasNarration || room.busy || room.paused || !!room.combat?.active || room.phase === "battle" || tableBusy || room.phase === "aftermath" || (room.pending_trade?.status === "open" || !!room.pending_level_ups?.length)
                    }
                    placeholder={
                      hasNarration
                        ? offFocus ? "如果想打断当前交流，请写下要说的话或要做的事…" : "描述你的行动，或说出角色的台词…"
                        : "等待 DM 开场…"
                    }
                    onKeyDown={(e) => {
                      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                        e.preventDefault();
                        submit(offFocus);
                      }
                    }}
                  />
                  {room.combat?.map && room.combat.active && <p className="rule-note">当前处于地图战斗。<button className="text-button" onClick={()=>setPage("combat")}>打开战场</button></p>}
                  {room.phase === "aftermath" && <p className="rule-note">战果已保存，等待DM完成战后叙述。</p>}
                  <div className="composer-bottom">
                    <div className="dice-tools">
                      <Dices size={16} />
                      <input
                        aria-label="骰子表达式"
                        value={dice}
                        onChange={(e) => setDice(e.target.value)}
                        maxLength={40}
                      />
                      <div className="dice-quick">
                        {QUICK_DICE.map((d) => (
                          <button
                            key={d}
                            type="button"
                            className={dice === d ? "active" : ""}
                            onClick={() => setDice(d)}
                          >
                            {d}
                          </button>
                        ))}
                      </div>
                      <button
                        className="roll"
                        disabled={
                          !selected ||
                          !hasNarration ||
                          pending ||
                          room.busy ||
                          room.paused
                        }
                        onClick={() =>
                          act(() =>
                            api(apiRoot + "/dice", {
                              character_id: selected,
                              notation: dice,
                              request_id: requestId(),
                            }),
                          )
                        }
                      >
                        掷骰
                      </button>
                    </div>
                    <span className="shortcut" aria-hidden="true">
                      <kbd>{submitKey}</kbd>
                      <kbd>↵</kbd>
                    </span>
                    <button
                      className="primary"
                      disabled={
                        !selected ||
                        !hasNarration ||
                        !text.trim() || !!room.coc_pending || (!!room.coc_current && selected !== room.coc_current) ||
                        pending ||
                        room.busy ||
                        room.paused || !!room.combat?.active || room.phase === "battle" || tableBusy || room.phase === "aftermath" || (room.pending_trade?.status === "open" || !!room.pending_level_ups?.length)
                      }
                      onClick={() => submit(offFocus)}
                    >
                      <Send size={15} />
                      {offFocus ? "主动插话" : "提交行动"}
                    </button>
                  </div>
                </div>
                {room.table_rest && channel === "story" && <TableDock key={room.id} roomId={room.id} rest={room.table_rest} job={room.story_power}>
                  <RestPanel rest={room.table_rest} pending={pending} send={tableSend} party={room.characters} />
                  <TableProfilePanel key={tableActor?.id} actor={tableActor} job={room.story_power}
                    busy={room.busy} pending={pending || !!room.table_rest.vote || room.paused || room.phase === "battle" || room.phase === "aftermath"} error={room.error}
                    canUse={hasNarration && !pending && !tableBusy && !room.table_rest.reason}
                    send={tableSend} />
                  {room.is_host && room.characters.filter((c) => c.id !== tableActor?.id && c.can_manage_ai &&
                    (c.table?.preparation || c.table?.recovery)).map(c =>
                    <TableProfilePanel key={c.id} actor={c} job={null} busy={room.busy}
                      pending={pending || tableBusy} canUse={false} send={tableSend} />)}
                </TableDock>}
              </main>

            </div>
          </>
        )}
      </div>
      {room && <TradeDialog room={room} onChange={()=>load(room.id)}/>}
      {page && (
        <div className="modal-backdrop" onClick={closePanel}>
          <section
            className={
              "modal " + (page === "combat" && room?.combat?.map ? "tactical-modal " : "") +
              (["recap", "rules", "combat", "sheet", "story-history", "story-party"].includes(page)
                ? "wide"
                : "")
            }
            role="dialog"
            aria-modal="true"
            aria-label={PAGE_TITLES[page] || "面板"}
            onClick={(e) => e.stopPropagation()}
          >
            <button
              className="modal-close icon-button"
              aria-label="关闭面板"
              onClick={closePanel}
            >
              <X size={18} />
            </button>
            {page === "story-campaigns" && room && <><ModalTitle icon={<Compass size={19}/>} title="战役导航"/>{campaignNavigation}</>}
            {page === "story-party" && partyMenu}
            {page === "story-history" && room && <section className="story-history-menu">
              <div className="story-history-heading">
                <ModalTitle icon={<BookOpen size={19}/>} title="冒险记录"/>
                <div className="story-heading-actions">
                  {room.is_host && <button className="text-button" onClick={()=>setPage("checkpoints")}><GitBranch size={14}/>剧情存档</button>}
                  <button className="text-button" onClick={jumpToLatest}>回到最新 <ArrowDown size={13}/></button>
                </div>
              </div>
              {storyHistory}
            </section>}
            {page === "adventure-library" && room?.is_host && room.adventure && <>
              <ModalTitle icon={<BookOpen size={19} />} title={room.adventure.title + " · 主持资料"} />
              <AdventureLibrary key={room.adventure.collection_id} roomId={room.id} collection={room.adventure.collection_id} />
            </>}
            {page === "rules" && <DndReference />}
            {page === "combat" && room && (
              room.combat?.kernel === "combat-v2.1" ? <CombatPanel title={room.story_location?.location || room.name} party={room.characters} key={room.combat.encounter_id} roomId={room.id} roomRevision={room.revision} isHost={room.is_host} onReturn={()=>setPage("")} onChange={()=>load(room.id)} /> : room.combat?.map ? <BattleEncounter key={room.id} embeddedRoomId={room.id} onReturnToStory={()=>setPage("")} onChange={()=>load(room.id)} /> : room.combat?.active ? <DndCombat room={room} onChange={() => load(room.id)} /> : <section className="rule-panel"><h2>当前处于剧情阶段</h2><p>DM 会根据行动与局势判断是否进入战斗，建立战场后将自动展示地图。</p><button onClick={()=>setPage("")}>返回剧情</button></section>
            )}
            {page === "models" && (
              <ModelSettings
                profiles={profiles}
                onSaved={reloadBoot}
                onError={setError}
              />
            )}
            {page === "host" && room?.is_host && (isCoc ? <CocKeeper key={room.id} choices={room.coc_madness || []} investigators={room.characters} disabled={pending || room.busy || room.paused} send={cocSend} /> : isDnd && <DndHost room={room} onChange={() => load(room.id)} />)}
            {page === "new" && (
              <NewRoom
                key={ruleset}
                ruleset={ruleset}
                profiles={profiles}
                onCreated={async (r: Room) => {
                  await reloadBoot();
                  show(r);
                  setPage("");
                }}
                onError={setError}
              />
            )}
            {page === "join" && <JoinForm onJoin={join} onError={setError} />}
            {page === "handoff" && focus && (
              <Handoff
                c={focus}
                profiles={profiles}
                pending={pending}
                onSubmit={(t, p) => control(focus, "ai", t, p)}
              />
            )}
            {page === "character" && (
              <CharacterForm
                profiles={profiles}
                onSubmit={async (data) => {
                  const result = await api(apiRoot + "/characters", data);
                  const updated = await load(room!.id);
                  const added = updated.characters.find((character) => character.id === result.character_id);
                  if (added?.dnd && !added.dnd.configured) {
                    setFocus(added);
                    setPage("sheet");
                  } else setPage("");
                }}
                onError={setError}
              />
            )}
            {page === "settings" && room && (
              <RoomSettings
                room={room}
                profiles={profiles}
                onSave={async (data) => {
                  await api(apiRoot + "/settings", data);
                  await load(room.id);
                  setPage("");
                }}
                onError={setError}
                onModels={() => setPage("models")}
                canManageModels={boot.is_owner}
                onInvite={invite}
                onDelete={async () => {
                  await api("/rooms/" + room.id, undefined, "DELETE");
                  if (wanted.current === room.id) {
                    goLobby();
                    setPage("");
                    setFocus(null);
                  }
                  if (localStorage.getItem("ember-room") === room.id)
                    localStorage.setItem("ember-room", "");
                  setNotice("战役“" + room.name + "”已删除。");
                  await reloadBoot();
                }}
              />
            )}
            {page === "sheet" && live && (
              <>
                <ModalTitle
                  icon={
                    <Portrait
                      name={live.name}
                      index={
                        room?.characters.findIndex((c) => c.id === live.id) ??
                        0
                      }
                      classId={live.dnd?.class_id}
                      companionId={live.companion_id}
                      human={live.mode === "human"}
                      size="lg"
                    />
                  }
                  title={live.name}
                >
                  <Chip>{live.role}</Chip>
                  <Chip
                    tone={live.mode === "ai" ? "ai" : "gold"}
                    icon={
                      live.mode === "ai" ? (
                        <Bot size={11} />
                      ) : (
                        <UserRound size={11} />
                      )
                    }
                  >
                    {live.mode === "ai" ? "AI 托管" : "真人控制"}
                  </Chip>
                </ModalTitle>
                <div className="sheet-stats">
                  <div>
                    <span>
                      <Heart size={13} />
                      生命值
                    </span>
                    <strong>
                      {live.hp}
                      <small> / {live.max_hp}</small>
                    </strong>
                    <Meter value={live.hp} max={live.max_hp} />
                  </div>
                  {isDnd && <div>
                    <span>
                      <Shield size={13} />
                      护甲等级
                    </span>
                    <strong>{live.ac}</strong>
                  </div>}
                </div>
                {room && ((isDnd && !!live.dnd?.class_id) || (isCoc && !!investigatorPortrait(live,room.coc_catalog))) && live.can_control && <label className="story-portrait-picker">
                  通用立绘
                  <select aria-label="通用立绘" value={live.portrait_style ?? "default"} disabled={pending}
                    onChange={e=>{
                      const style=e.currentTarget.value;
                      void act(()=>api(apiRoot + "/characters/" + live.id + "/portrait",{style},"PUT"));
                    }}>
                    <option value="default">默认通用款</option>
                    <option value="male">男性款</option>
                    <option value="female">女性款</option>
                  </select>
                </label>}
                {room && isCoc && <CocInvestigator key={live.id} actor={room.characters.find(c => c.id === live.id) || live} catalog={room.coc_catalog} disabled={pending || room.busy || room.paused} send={cocSend} />}
                {room && isDnd && (
                  live.dnd && (!live.dnd.configured || live.dnd.creation_training) ? <CharacterCreation
                    character={live}
                    room={room}
                    onChange={async () => {
                      const updated = await load(room.id);
                      setFocus(updated.characters.find((character) => character.id === live.id) || null);
                    }}
                  /> : <DndSheet
                    character={live}
                    room={room}
                    onChange={async () => {
                      const updated = await load(room.id);
                      setFocus(
                        updated.characters.find((c) => c.id === live.id) ||
                          null,
                      );
                    }}
                  />
                )}
                <h3>
                  <Drama size={15} />
                  性格与扮演
                </h3>
                <p className="preserve">
                  {live.persona || "角色私密资料仅对控制者开放。"}
                </p>
                <h3>
                  <Bot size={15} />
                  当前托管交代
                </h3>
                <p className="preserve">
                  {live.handoff || "暂无生效中的交代。"}
                </p>
                {(live.can_control || live.can_manage_ai) && (
                  <div className="modal-actions">
                    {(live.can_control || live.can_manage_ai) &&
                      live.mode === "ai" && (
                        <button
                          className="secondary"
                          onClick={() => setPage("handoff")}
                        >
                          <Settings size={15} />
                          调整托管 / 模型
                        </button>
                      )}
                    {live.can_control && (
                      <button
                        className="primary"
                        onClick={() =>
                          live.mode === "ai"
                            ? control(live, "human")
                            : setPage("handoff")
                        }
                      >
                        {live.mode === "ai" ? (
                          <UserRound size={15} />
                        ) : (
                          <Bot size={15} />
                        )}
                        {live.mode === "ai" ? "接管这个角色" : "交给 AI"}
                      </button>
                    )}
                  </div>
                )}
              </>
            )}
            {page === "checkpoints" && room?.is_host && (
              <SceneCheckpoints key={room.id} apiRoot={apiRoot} pending={pending} onBranch={forkScene} />
            )}
            {page === "recap" && (
              <>
                <ModalTitle icon={<ScrollText size={19} />} title="前情提要">
                  {recap && (
                    <Chip>
                      #{recap.from + 1} – #{recap.until}
                    </Chip>
                  )}
                  {recap?.fallback && (
                    <Chip tone="warn" title="未生成摘要，以下为原始记录">
                      原始记录
                    </Chip>
                  )}
                </ModalTitle>
                {loadingRecap ? (
                  <div className="loading-box">
                    <LoaderCircle className="spin" size={18} />
                    正在整理…
                  </div>
                ) : (
                  recap && (
                    <>
                      <div className="recap-summary preserve">{renderEmphasis(recap.text)}</div>
                      <div className="recap-actions">
                        <button
                          className="primary"
                          disabled={pending}
                          onClick={() =>
                            act(async () => {
                              await api(apiRoot + "/read", {
                                until: recap.until,
                              });
                              setNotice("已确认阅读至 #" + recap.until);
                              setPage("");
                            })
                          }
                        >
                          <Check size={16} />
                          确认已读
                        </button>
                        <span>仅含你可见的记录；确认后才会推进阅读位置</span>
                      </div>
                      <h3>
                        <BookOpen size={15} />
                        原始事件
                        <span className="count">{recap.events.length}</span>
                      </h3>
                      <div className="recap-events">
                        {recap.events.map((e) => (
                          <EventView
                            event={e}
                            key={e.seq}
                            party={room?.characters}
                          />
                        ))}
                      </div>
                    </>
                  )
                )}
              </>
            )}
          </section>
        </div>
      )}
      {inviteUrl && (
        <div className="modal-backdrop">
          <section
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-label="邀请链接"
          >
            <button
              className="modal-close icon-button"
              onClick={() => setInviteUrl("")}
              aria-label="关闭邀请"
            >
              <X size={18} />
            </button>
            <ModalTitle icon={<Link size={19} />} title="邀请链接" />
            <textarea
              readOnly
              rows={2}
              className="invite-url"
              value={inviteUrl}
              aria-label="邀请链接"
              onFocus={(e) => e.target.select()}
            />
            <Hint>链接只能使用一次；对方需要能访问这台电脑上的应用。</Hint>
            <div className="modal-actions">
              <button
                className="primary"
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(inviteUrl);
                    setNotice("邀请链接已复制");
                    setInviteUrl("");
                  } catch {
                    setNotice("请手动复制上方链接。");
                  }
                }}
              >
                <Copy size={15} />
                复制链接
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}

function flatRolls(rolls: unknown): string {
  return Array.isArray(rolls)
    ? (rolls as unknown[]).flat(4).join(", ")
    : "";
}

function renderEmphasis(text: string): React.ReactNode {
  const parts: React.ReactNode[] = [];
  let end = 0;
  const inline = /`[^`\r\n]*`|\\([\\*])|(?<!\*)\*\*(?![\s*])([^*\r\n]+?)(?<!\s)\*\*(?!\*)/g;
  for (const match of text.matchAll(inline)) {
    const start = match.index;
    parts.push(text.slice(end, start));
    parts.push(match[2] === undefined ? match[1] ?? match[0] : <strong key={start}>{match[2]}</strong>);
    end = start + match[0].length;
  }
  return parts.length ? [...parts, text.slice(end)] : text;
}

function EventView({
  event: e,
  party,
}: {
  event: GameEvent;
  party?: Character[];
}) {
  if (e.kind === "coc_clue")
    return (
      <article className="rule-event" id={"event-" + e.seq}>
        <div>
          <BookOpen size={14} />
          <span>KP 私有线索</span>
          <small>{time(e.at)} · #{e.seq}</small>
        </div>
        <p className="preserve">{renderEmphasis(e.text)}</p>
      </article>
    );
  if (e.kind === "rules" && e.operation !== "check")
    return (
      <article className="rule-event" id={"event-" + e.seq}>
        <div>
          <Dices size={14} />
          <span>规则结算</span>
          <small>
            {time(e.at)} · #{e.seq}
          </small>
        </div>
        <p>{e.text}</p>
      </article>
    );
  if (e.kind === "dice" || e.operation === "check") {
    const r = e.result;
    const rolled = flatRolls(r?.rolls);
    const d20 = /^1?d20\b/i.test(r?.notation || "") && !rolled.includes(",");
    const edge = !d20 ? "" : rolled === "20" ? " crit" : rolled === "1" ? " fumble" : "";
    return (
      <div className={"dice-event" + edge} id={"event-" + e.seq}>
        <span className="die">
          <Dices size={15} />
        </span>
        {r && typeof r.total === "number" ? (
          <>
            <b>{e.actor}</b>
            <code>{r.notation}</code>
            {rolled && <span className="rolled">[{rolled}]</span>}
            {r.heroic_inspiration_reroll && <span>英勇激励重掷（原骰 {flatRolls(r.original_rolls)}）</span>}
            {r.guidance_bonus && <span>神导术 +{r.guidance_bonus}</span>}
            {r.pass_without_trace_bonus && <span>行动无踪 +{r.pass_without_trace_bonus}</span>}
            {r.check_adjustments?.map((adjustment) => (
              <span key={adjustment.name}>{adjustment.name} +{adjustment.roll.total}</span>
            ))}
            <strong>{r.total}{typeof r.dc === "number" && ` / DC ${r.dc}`}</strong>
            {typeof r.success === "boolean" && <span>{r.success ? "成功" : "失败"}</span>}
          </>
        ) : (
          <span>{e.text}</span>
        )}
        <small>#{e.seq}</small>
      </div>
    );
  }
  const narrative = e.kind === "narration",
    action = e.kind === "action" || e.kind === "story_power";
  if (!narrative && !action)
    return (
      <div className="system-event" id={"event-" + e.seq}>
        <span>{e.text}</span>
        <small>#{e.seq}</small>
      </div>
    );
  const index = party?.findIndex((c) => c.id === e.character_id) ?? -1;
  const ai = e.controller === "ai";
  return (
    <article
      className={
        "event " + (narrative ? "dm-event" : "action-event" + (ai ? " by-ai" : ""))
      }
      id={"event-" + e.seq}
    >
      {narrative ? (
        <div className="event-avatar dm">
          <Sparkles size={17} />
        </div>
      ) : (
        <Portrait
          name={e.actor}
          index={index < 0 ? hash(e.actor) : index}
          classId={index < 0 ? undefined : party?.[index].dnd?.class_id}
          companionId={ai ? e.companion_id : undefined}
          human={e.controller === "human"}
          circle
        />
      )}
      <div className="event-body">
        <div className="event-meta">
            <strong>{narrative ? (e.actor === "KP" ? "守秘人" : "地下城主") : e.actor}</strong>
          <span className="event-badge">
            {narrative ? (
                e.actor === "KP" ? "KP" : "DM"
            ) : ai ? (
              <>
                <Bot size={10} />
                {companionName(e.companion_id) ? `由 ${companionName(e.companion_id)} 饰演` : "AI 队友"}
              </>
            ) : (
              <>
                <UserRound size={10} />
                玩家
              </>
            )}
          </span>
          <time>{time(e.at)}</time>
          <small>#{e.seq}</small>
        </div>
        <div className="event-text">{narrative ? renderEmphasis(e.text) : e.text}</div>
      </div>
    </article>
  );
}
function ProfileSelect({
  profiles,
  value,
  onChange,
  placeholder,
}: {
  profiles: Profile[];
  value: string;
  onChange: (s: string) => void;
  placeholder?: string;
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      {placeholder && <option value="" disabled>{placeholder}</option>}
      {profiles.map((p) => (
        <option key={p.id} value={p.id}>
          {p.name} · {p.model}
        </option>
      ))}
    </select>
  );
}
function SceneCheckpoints({ apiRoot, pending, onBranch }: {
  apiRoot: string;
  pending: boolean;
  onBranch: (eventSeq: number, requestId: string) => Promise<void>;
}) {
  const [checkpoints, setCheckpoints] = useState<SceneCheckpoint[] | null>(null);
  const [selected, setSelected] = useState<(SceneCheckpoint & {requestId: string}) | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api(apiRoot + "/checkpoints").then(
      data => { if (active) setCheckpoints(data.checkpoints); },
      err => { if (active) setError(err.message); },
    );
    return () => { active = false; };
  }, [apiRoot]);
  return <>
    <ModalTitle icon={<GitBranch size={19} />} title="剧情存档" />
    {error ? <Hint tone="warn">{error}</Hint> : checkpoints === null ? (
      <div className="loading-box"><LoaderCircle className="spin" size={18} />正在读取…</div>
    ) : checkpoints.length === 0 ? (
      <Hint>还没有可用的存档点。下一次剧情结算后会自动保存。</Hint>
    ) : selected ? (
      <div className="checkpoint-entry">
        <strong>从第 {selected.scene_round} 幕结束时另开分支？</strong>
        <p>下一次行动从第 {selected.scene_round + 1} 幕开始。原战役可在大厅继续进入。</p>
        <p>{selected.text}</p>
        <div className="checkpoint-actions">
          <button className="secondary" disabled={pending} onClick={() => setSelected(null)}>返回列表</button>
          <button className="primary" disabled={pending} onClick={() => void onBranch(selected.event_seq, selected.requestId)}>
            {pending ? "正在创建…" : "创建并进入分支"}
          </button>
        </div>
      </div>
    ) : (
      <div className="checkpoint-list">
        {checkpoints.map(entry => <article className="checkpoint-entry" key={entry.event_seq}>
          <strong>第 {entry.scene_round} 幕结束</strong>
          <p>{entry.text}</p>
          <button className="secondary" disabled={pending} onClick={() => setSelected({...entry, requestId: requestId()})}>从这里另开分支</button>
        </article>)}
      </div>
    )}
  </>;
}

function ModelSettings({
  profiles,
  onSaved,
  onError,
}: {
  profiles: Profile[];
  onSaved: () => Promise<unknown>;
  onError: (s: string) => void;
}) {
  const empty = {
    id: "",
    name: "",
    base_url: "https://",
    model: "",
    api_key: "",
    tools: true,
    vision: null as boolean | null,
    stream: true,
    protocol: "openai" as NonNullable<Profile["protocol"]>,
    timeout_seconds: 300,
  };
  const [form, setForm] = useState(empty),
    [busy, setBusy] = useState(false),
    [status, setStatus] = useState("");
  const [tests, setTests] = useState<Record<string, ModelRetryStatus>>({});
  const watchingTests = Object.values(tests).some(test => ["testing", "waiting"].includes(test.status));
  useEffect(() => {
    let active = true;
    async function refresh() {
      try {
        const result = await api("/profiles/tests");
        if (active) setTests(result.tests ?? {});
      } catch {
        // The next poll can resume after a local connection interruption.
      }
    }
    void refresh();
    const timer = watchingTests ? window.setInterval(refresh, 2500) : undefined;
    return () => { active = false; window.clearInterval(timer); };
  }, [watchingTests]);
  async function probe(id: string, cancel: boolean) {
    try {
      const result = await api("/profiles/" + id + "/test", cancel ? undefined : {}, cancel ? "DELETE" : "POST");
      setTests(current => {
        const next = {...current};
        if (cancel) delete next[id];
        else next[id] = result;
        return next;
      });
    } catch (error) {
      onError((error as Error).message);
    }
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setStatus("");
    try {
      const p = await api("/profiles", {
        ...form,
        id: form.id || undefined,
        api_key: form.api_key || undefined,
      });
      setForm({ ...form, id: p.id, api_key: "" });
      await onSaved();
      setStatus("配置已保存，可以测试连接。");
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <ModalTitle icon={<Cpu size={19} />} title="模型与连接">
        <Chip>{profiles.length} 个配置</Chip>
      </ModalTitle>
      <div className="profile-list">
        {profiles.map((p) => (
          <div
            className={
              "profile-item" + (form.id && form.id === p.id ? " active" : "")
            }
            key={p.id}
          >
            <button
              type="button"
              disabled={p.demo}
              onClick={() => {
                if (!p.demo)
                  setForm({
                    id: p.id,
                    name: p.name,
                    model: p.model,
                    base_url: p.base_url || "",
                    api_key: "",
                    tools: p.tools !== false,
                    vision: p.vision ?? null,
                    protocol: p.protocol ?? "openai",
                    stream: p.stream !== false,
                    timeout_seconds: p.timeout_seconds ?? 300,
                  });
              }}
            >
              <span className="profile-icon">
                {p.demo ? <Compass size={15} /> : <Bot size={15} />}
              </span>
              <strong>{p.name}</strong>
              <small>{p.model}</small>
            </button>
            {p.demo ? (
              <Chip>内置</Chip>
            ) : (
              <div className="profile-probe">
                <button type="button" className="text-button" disabled={busy}
                  onClick={() => void probe(p.id, ["testing", "waiting"].includes(tests[p.id]?.status))}>
                  {["testing", "waiting"].includes(tests[p.id]?.status) ? "停止测试" : "测试连接"}
                </button>
                {tests[p.id] && <small role="status" title={tests[p.id].error}>
                  {["waiting", "testing"].includes(tests[p.id].status) && modelRetryLabel(tests[p.id])}
                  {tests[p.id].status === "success" && `${tests[p.id].route === "backup" ? "备用接口" : ""}连接成功 · ${tests[p.id].text ?? ""}`}
                  {tests[p.id].status === "failed" && tests[p.id].error}
                </small>}
              </div>
            )}
          </div>
        ))}
      </div>
      <div className="inline-actions">
        <button className="text-button" onClick={() => setForm(empty)}>
          <Plus size={14} />
          添加新模型
        </button>
        <button
          className="text-button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              const r = await api("/import-opencode", {});
              await onSaved();
              setStatus(
                "已从本机 OpenCode 导入 " + r.profiles.length + " 个模型。",
              );
            } catch (e) {
              onError((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <Download size={14} />
          从本机 OpenCode 导入
        </button>
      </div>
      <form className="form-card" onSubmit={save}>
        <h3>{form.id ? "编辑 · " + form.name : "新模型"}</h3>
        <div className="form-row">
          <label>
            配置名称
            <input
              required
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
              placeholder="例如：我的 DeepSeek"
            />
          </label>
          <label>
            模型 ID
            <input
              required
              value={form.model}
              onChange={(e) => setForm({ ...form, model: e.target.value })}
              placeholder="deepseek-v4-flash"
            />
          </label>
        </div>
        <label>
          接口基础地址
          <input
            required
            type="url"
            value={form.base_url}
            onChange={(e) => setForm({ ...form, base_url: e.target.value })}
            placeholder={form.protocol === "gemini" ? "https://generativelanguage.googleapis.com/v1beta" : "https://example.com/v1"}
          />
        </label>
        <label>
          接口协议
          <select value={form.protocol} onChange={(e) => setForm({ ...form, protocol: e.target.value as typeof form.protocol })}>
            <option value="openai">OpenAI Chat Completions</option>
            <option value="anthropic">Claude Messages</option>
            <option value="responses">OpenAI Responses</option>
            <option value="gemini">Google Gemini 原生接口</option>
          </select>
        </label>
        <label>
          模组图片输入
          <select value={form.vision === null ? "auto" : form.vision ? "on" : "off"}
            onChange={(e) => setForm({ ...form, vision: e.target.value === "auto" ? null : e.target.value === "on" })}>
            <option value="auto">按模型自动识别</option>
            <option value="on">启用</option>
            <option value="off">关闭</option>
          </select>
        </label>
        <label>
          API Key
          <input
            type="password"
            autoComplete="off"
            value={form.api_key}
            onChange={(e) => setForm({ ...form, api_key: e.target.value })}
            placeholder={
              form.id ? "留空保留现有密钥" : "本地无认证接口可以留空"
            }
          />
        </label>
        <label>
          单次模型请求最长等待（秒）
          <input type="number" min={30} max={900} required value={form.timeout_seconds}
            onChange={(e) => setForm({ ...form, timeout_seconds: Number(e.target.value) })} />
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={form.stream}
            onChange={(e) => setForm({ ...form, stream: e.target.checked })} />
          流式接收模型响应（推荐；完整接收后发布剧情）
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={form.tools}
            onChange={(e) => setForm({ ...form, tools: e.target.checked })}
          />
          启用 DM 工具调用（真实掷骰与 HP / 状态更新）
        </label>
        <div className="modal-actions">
          <span className="actions-note">
            <KeyRound size={13} />
            密钥只保存在本机后端
          </span>
          <button className="primary" disabled={busy}>
            {busy ? (
              <LoaderCircle className="spin" size={16} />
            ) : (
              <Check size={16} />
            )}
            保存配置
          </button>
        </div>
        {status && (
          <p className="success" role="status">
            <CircleCheck size={14} />
            {status}
          </p>
        )}
      </form>
    </>
  );
}
function NewRoom({
  ruleset,
  profiles,
  onCreated,
  onError,
}: {
  ruleset: Ruleset;
  profiles: Profile[];
  onCreated: (r: Room) => Promise<void>;
  onError: (s: string) => void;
}) {
  const [example, setExample] = useState(ruleset === "coc7");
  const [name, setName] = useState(ruleset === "coc7" ? "钟楼底下的回声" : ruleset === "freeform" ? "" : "渡鸦旅店的来信"),
    [adventure, setAdventure] = useState(""),
    [startingLevel, setStartingLevel] = useState<number>(),
    [adventurePremise, setAdventurePremise] = useState(""),
    [premise, setPremise] = useState(
      ruleset === "dnd2024" ? "雨夜，你们在渡鸦旅店收到一封没有署名的委托信。北边废弃的灯塔昨夜再次亮起，守灯人却早已失踪。" : "",
    ),
    [profile, setProfile] = useState(
      profiles.find((p) => !p.demo)?.id || "demo",
    ),
    [hero, setHero] = useState("艾林"),
    [persona, setPersona] = useState(
      ruleset === "dnd2024" ? "谨慎而好奇的游侠，重视同伴，不轻易许下承诺。" : "",
    ),
    [busy, setBusy] = useState(false),
    [importFile, setImportFile] = useState<File | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      let r;
      if (importFile) {
        const content = await importFile.text();
        r = importFile.name.endsWith(".json")
          ? await api("/restore", {
              name,
              bundle: JSON.parse(content),
              dm_profile: profile,
            })
          : await api("/import", {
              name,
              markdown: content,
              dm_profile: profile,
            });
      } else
        r = await api("/rooms", {
          name, ruleset, coc_example: ruleset === "coc7" && example,
          premise: adventure ? adventurePremise : premise,
          dm_profile: profile,
          character_name: hero,
          persona,
          adventure_id: adventure || null,
          starting_level: ruleset === "dnd2024" ? startingLevel : undefined,
          prepare_party: true,
        });
      await onCreated(r);
    } catch (e) {
      onError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <ModalTitle icon={<Plus size={20} />} title={"新建战役 · " + RULESET_NAMES[ruleset]} />
      <form onSubmit={submit}>
        <div className="form-row">
          <label>
            战役名称
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              maxLength={100}
            />
          </label>
          <label>
            主持模型
            <ProfileSelect
              profiles={profiles}
              value={profile}
              onChange={setProfile}
            />
          </label>
        </div>
        {profile === "demo" && (
          <Hint tone="warn">
            离线演示使用固定叙事，只用于体验流程，不会调用外部模型。
          </Hint>
        )}
        {!importFile && (
          <>
            {ruleset !== "freeform" && <AdventureSelect value={adventure} ruleset={ruleset} startingLevel={startingLevel} onLevelChange={setStartingLevel} onChange={id => {
              setAdventure(id);
              if (id && ruleset === "coc7") { setExample(false); if (name === "钟楼底下的回声") setName(""); }
            }} disabled={busy} />}
            {ruleset === "coc7" && <label><input type="checkbox" checked={example} onChange={e => {
              setExample(e.target.checked);
              if (e.target.checked) { setAdventure(""); if (!name.trim()) setName("钟楼底下的回声"); }
            }} /> 使用原创短模组《钟楼底下的回声》</label>}
            {adventure && profile === "demo" && <Hint tone="warn">所选模组需要支持工具调用的真实主持模型。</Hint>}
            <label>
              {adventure ? "补充开场要求（可选）" : "战役背景"}
              <textarea
                disabled={ruleset === "coc7" && example}
                placeholder={example ? "示例使用自带的港镇背景" : undefined}
                value={adventure ? adventurePremise : premise}
                onChange={(e) => adventure ? setAdventurePremise(e.target.value) : setPremise(e.target.value)}
                rows={4}
              />
            </label>
            <div className="form-row">
              <label>
                你的角色
                <input
                  required
                  value={hero}
                  onChange={(e) => setHero(e.target.value)}
                />
              </label>
              <label>
                扮演要点
                <input
                  value={persona}
                  onChange={(e) => setPersona(e.target.value)}
                />
              </label>
            </div>
          </>
        )}
        <label className="file-label">
          <Upload size={16} />
          {importFile
            ? importFile.name
            : "或导入旧战役 state.md / 本应用导出的 JSON"}
          <input
            type="file"
            accept=".md,.json"
            onChange={(e) => setImportFile(e.target.files?.[0] || null)}
          />
        </label>
        {importFile && (
          <button
            className="text-button"
            type="button"
            onClick={() => setImportFile(null)}
          >
            <X size={13} />
            取消导入
          </button>
        )}
        <div className="modal-actions">
          {!importFile && (
            <span className="actions-note">
              <Bot size={13} />
              另附两位 AI 队友，可邀请朋友接管
            </span>
          )}
          <button className="primary" disabled={busy}>
            {busy ? (
              <LoaderCircle className="spin" size={16} />
            ) : (
              <Check size={16} />
            )}
            建立战役
          </button>
        </div>
      </form>
    </>
  );
}
function JoinForm({
  onJoin,
  onError,
}: {
  onJoin: (s: string) => Promise<void>;
  onError: (s: string) => void;
}) {
  const [code, setCode] = useState(""),
    [busy, setBusy] = useState(false);
  return (
    <>
      <ModalTitle icon={<Link size={19} />} title="加入战役" />
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            let c = code.trim();
            if (c.includes("://"))
              c = new URL(c).searchParams.get("invite") || "";
            await onJoin(c);
          } catch (e) {
            onError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          邀请链接或邀请码
          <input
            required
            autoFocus
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="粘贴主持者发来的链接或邀请码"
          />
        </label>
        <div className="modal-actions">
          <button className="primary" disabled={busy}>
            {busy ? (
              <LoaderCircle className="spin" size={16} />
            ) : (
              <ArrowRight size={16} />
            )}
            加入队伍
          </button>
        </div>
      </form>
    </>
  );
}
function Handoff({
  c,
  profiles,
  pending,
  onSubmit,
}: {
  c: Character;
  profiles: Profile[];
  pending: boolean;
  onSubmit: (t: string, p: string) => void;
}) {
  const [text, setText] = useState(c.handoff || ""),
    [p, setP] = useState(c.profile_id);
  const managing = !!c.can_manage_ai && !c.can_control;
  return (
    <>
      <ModalTitle
        icon={<Bot size={19} />}
        title={(managing ? "调整 AI · " : "交给 AI · ") + c.name}
      />
      <label>
        托管模型
        <ProfileSelect profiles={profiles} value={p} onChange={setP} />
      </label>
      <label>
        行动方向与扮演要点
        <textarea
          autoFocus
          rows={7}
          value={text}
          onChange={(e) => setText(e.target.value)}
          maxLength={10000}
          placeholder="继续调查商队，先和队伍去码头。别主动开战；面对守卫保持礼貌，别透露雇主。说话简短、有点嘴硬，很在意米拉的安全。"
        />
      </label>
      <Hint>
        {managing
          ? "只修改这位未分配 AI 的模型和交代，不会改变你的角色或阅读进度。"
          : "确认后当前进度会标记为已读。仅关闭页面不会自动托管。"}
      </Hint>
      <div className="modal-actions">
        <button
          className="primary"
          disabled={pending}
          onClick={() => onSubmit(text, p)}
        >
          <Bot size={16} />
          {managing ? "保存设置" : "确认交给 AI"}
        </button>
      </div>
    </>
  );
}
function CharacterForm({
  profiles,
  onSubmit,
  onError,
}: {
  profiles: Profile[];
  onSubmit: (d: unknown) => Promise<void>;
  onError: (s: string) => void;
}) {
  const [name, setName] = useState(""),
    [role, setRole] = useState("冒险者"),
    [persona, setPersona] = useState(""),
    [companion, setCompanion] = useState(profiles.find(p => p.companion_id)?.companion_id ?? ""),
    [profile, setProfile] = useState(
      profiles.find(p => p.companion_id)?.id ?? "",
    ),
    [busy, setBusy] = useState(false);
  return (
    <>
      <ModalTitle icon={<UserPlus size={19} />} title="添加队友" />
      <Hint>先填写姓名和扮演要点，下一步创建完整角色卡；职业与属性将在建卡时选择。</Hint>
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await onSubmit({
              name,
              role,
              persona,
              profile_id: profile,
              mode: "ai",
              companion_id: companion || null,
            });
          } catch (e) {
            onError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <div className="form-row">
          <label>
            名字
            <input
              required
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            职业 / 身份
            <input value={role} onChange={(e) => setRole(e.target.value)} />
          </label>
        </div>
        <label>
          性格与背景
          <textarea
            value={persona}
            onChange={(e) => setPersona(e.target.value)}
            rows={4}
          />
        </label>
        <label>
          AI 扮演者
          <select value={companion} onChange={(e) => {
            const id = e.target.value;
            setCompanion(id);
            setProfile(id ? profiles.find(p => p.companion_id === id)?.id ?? "" : profiles.find(p => !p.demo)?.id ?? "demo");
          }}>
            <option value="" disabled>选择伙伴人格</option>
            {Object.entries(COMPANION_NAMES).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <label>
          角色模型
          <ProfileSelect
            profiles={profiles}
            value={profile}
            onChange={setProfile}
            placeholder="选择已配置的模型"
          />
        </label>
        <div className="modal-actions">
          <button className="primary" disabled={busy || !profile || !companion}>
            <Plus size={16} />
            加入队伍
          </button>
        </div>
      </form>
    </>
  );
}
function RoomSettings({
  room,
  profiles,
  onSave,
  onError,
  onModels,
  canManageModels,
  onInvite,
  onDelete,
}: {
  room: Room;
  profiles: Profile[];
  onSave: (d: unknown) => Promise<void>;
  onError: (s: string) => void;
  onModels: () => void;
  canManageModels: boolean;
  onInvite: (c: Character) => void;
  onDelete: () => Promise<void>;
}) {
  const [profile, setProfile] = useState(room.dm_profile),
    [adventure, setAdventure] = useState(room.adventure?.collection_id || ""),
    [notes, setNotes] = useState(room.gm_notes || ""),
    [busy, setBusy] = useState(false);
  const [clockEdit, setClockEdit] = useState<{day: number; time: string} | null>(null);
  const clock = clockEdit ?? room.world_clock;
  return (
    <>
      <ModalTitle icon={<Settings size={19} />} title="战役设置" />
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await onSave({ dm_profile: profile, gm_notes: notes, adventure_id: adventure || null, world_clock: clockEdit ?? undefined });
          } catch (e) {
            onError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <label>
          DM 模型
          <ProfileSelect
            profiles={profiles}
            value={profile}
            onChange={setProfile}
          />
        </label>
        {canManageModels ? (
          <button className="text-button" type="button" onClick={onModels}>
            <Cpu size={14} />
            管理模型与连接
          </button>
        ) : (
          <Hint>模型由服务器管理员统一配置，这里只能选择已提供的模型。</Hint>
        )}
        {room.ruleset !== "freeform" && <AdventureSelect value={adventure} ruleset={room.ruleset} onChange={setAdventure} disabled={busy || room.busy} />}
        {adventure && profile === "demo" && <Hint tone="warn">请切换到真实 DM 模型后测试模组。</Hint>}
        {adventure !== (room.adventure?.collection_id || "") && room.events.some((event) => event.kind === "narration") && <Hint tone="warn">切换模组会保留现有剧情和角色；完整测试建议新建战役。</Hint>}
        <label>
          GM 私密备注
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={4}
            placeholder="只提供给 DM，不会进入队友上下文或玩家摘要。"
          />
        </label>
        {room.is_host && clock && <>
          <div className="form-row">
            <label>游戏内第几天
              <input type="number" min={1} max={1000000} value={Number.isFinite(clock.day) ? clock.day : ""} required
                onChange={e => setClockEdit({day:e.target.valueAsNumber, time:clock.time})} />
            </label>
            <label>游戏内时刻（24 小时制）
              <input type="time" value={clock.time} required
                onChange={e => setClockEdit({day:clock.day, time:e.target.value})} />
            </label>
          </div>
          <Hint>校准只调整剧情中的第几天和几点，规则计时继续沿用已累计的耗时。</Hint>
        </>}
        <div className="modal-actions">
          <button className="primary" disabled={busy || room.busy}>
            <Check size={16} />
            保存设置
          </button>
        </div>
      </form>
      {room.is_host && <>
        <h3>删除战役</h3>
        <Hint tone="warn">永久删除本战役的角色、剧情记录和邀请，所有参与者都将无法访问。需要保留时请先导出存档。</Hint>
        <button type="button" className="secondary" disabled={busy || room.busy} onClick={async () => {
          if (!window.confirm(`确定永久删除战役“${room.name}”？所有角色、剧情记录和邀请都会删除，此操作无法撤销。`)) return;
          setBusy(true);
          try {
            await onDelete();
          } catch (error) {
            onError((error as Error).message);
          } finally {
            setBusy(false);
          }
        }}>永久删除战役</button>
      </>}
      <h3>
        <UserPlus size={15} />
        邀请玩家
      </h3>
      <div className="invite-list">
        {room.characters.map((c, i) => {
          const taken = !!c.owner && c.owner !== room.member_id;
          return (
            <button key={c.id} disabled={taken} onClick={() => onInvite(c)}>
              <Portrait
                name={c.name}
                index={i}
                classId={c.dnd?.class_id}
                size="sm"
                companionId={c.companion_id}
                human={c.mode === "human"}
              />
              <span>{c.name}</span>
              {taken ? (
                <>
                  <Check size={14} />
                  已绑定玩家
                </>
              ) : (
                <>
                  <Link size={14} />
                  生成邀请
                </>
              )}
            </button>
          );
        })}
      </div>
      <Hint>邀请链接一次性有效；每个账号在同一战役只能绑定一位角色。</Hint>
    </>
  );
}
function MapArt() {
  return (
    <svg viewBox="0 0 540 460" aria-hidden="true">
      <defs>
        <pattern id="grid" width="35" height="35" patternUnits="userSpaceOnUse">
          <path
            d="M35 0H0V35"
            fill="none"
            stroke="currentColor"
            opacity=".13"
          />
        </pattern>
      </defs>
      <rect width="540" height="460" fill="url(#grid)" />
      <g stroke="currentColor" fill="none">
        <circle cx="286" cy="222" r="153" opacity=".2" />
        <circle cx="286" cy="222" r="141" opacity=".3" />
        <path d="M286 35V410M90 222H480" opacity=".15" />
        <path
          d="M160 300L213 198L248 256L294 147L330 230L360 189L416 302Z"
          strokeWidth="1.5"
        />
        <path d="M213 198L216 237L233 228M294 147L299 213L315 198M360 189L358 241L377 229" />
        <path
          d="M174 334Q217 306 253 329T328 318T414 322"
          strokeDasharray="4 6"
        />
        <path
          d="M271 288v-52h30v52M265 236l21-26 21 26M279 254h14M281 274h10"
          strokeWidth="1.5"
        />
        <circle cx="286" cy="222" r="5" fill="currentColor" />
        <path
          d="M286 68l-5 20h10ZM442 222l-20-5v10ZM286 376l5-20h-10ZM132 222l20 5v-10Z"
          fill="currentColor"
          stroke="none"
        />
      </g>
    </svg>
  );
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<App />);

function AuthScreen({
  legacy,
  onAuthenticated,
}: {
  legacy: boolean;
  onAuthenticated: () => Promise<void>;
}) {
  const [register, setRegister] = useState(legacy),
    [username, setUsername] = useState(""),
    [password, setPassword] = useState(""),
    [displayName, setDisplayName] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const invited = new URLSearchParams(location.search).has("invite");
  return (
    <main className="auth-shell">
      <div className="auth-art">
        <MapArt />
      </div>
      <section className="auth-card">
        <div className="brand auth-brand">
          <Brand />
        </div>
        <h1>{register ? "注册账号" : "登录"}</h1>
        {legacy && (
          <Hint tone="warn">
            检测到旧版浏览器存档身份。请在当前浏览器注册账号，原有战役、个人角色和阅读进度将一并保留。
          </Hint>
        )}
        {invited && <Hint>登录后会自动领取邀请的角色。</Hint>}
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError("");
            try {
              await api(
                register ? "/auth/register" : "/auth/login",
                register
                  ? { username, password, display_name: displayName }
                  : { username, password },
              );
              await onAuthenticated();
            } catch (e) {
              setError((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          <label>
            用户名
            <span className="input-icon">
              <UserRound size={15} />
              <input
                required
                name="username"
                autoComplete="username"
                minLength={register ? 3 : 1}
                maxLength={40}
                pattern={register ? "[a-zA-Z0-9_.-]+" : undefined}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder={register ? "字母、数字、下划线，至少 3 位" : ""}
              />
            </span>
          </label>
          {register && (
            <label>
              显示名称
              <span className="input-icon">
                <Drama size={15} />
                <input
                  maxLength={40}
                  autoComplete="nickname"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="其他玩家看到的名字"
                />
              </span>
            </label>
          )}
          <label>
            密码
            <span className="input-icon">
              <KeyRound size={15} />
              <input
                required
                type="password"
                name="password"
                minLength={register ? 8 : 1}
                maxLength={200}
                autoComplete={register ? "new-password" : "current-password"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={register ? "至少 8 位" : ""}
              />
            </span>
          </label>
          {error && (
            <p className="inline-error" role="alert">
              {error}
            </p>
          )}
          <button className="primary full" disabled={busy}>
            {busy ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <ArrowRight size={16} />
            )}
            {register ? "注册并登录" : "登录"}
          </button>
        </form>
        <button
          className="text-button auth-switch"
          onClick={() => {
            setRegister(!register);
            setError("");
            setPassword("");
          }}
        >
          {register ? "已有账号？登录" : "还没有账号？注册"}
        </button>
      </section>
    </main>
  );
}
