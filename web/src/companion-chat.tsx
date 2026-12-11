import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { MessageCircle, Send, UserPlus, UsersRound, X } from "lucide-react";
import { requestId } from "./request-id";
import { Portrait } from "./ui";
import "./companion-chat.css";

type Message = {seq:number; kind:"human"|"topic"|"companion"; name:string; text:string; companion_id?:string};
type Companion = {id:string; name:string; guest:boolean; available:boolean};
type Guest = {companion_id:string; name:string; profile_id:string; model:string};
type Channel = {
  messages:Message[]; companions:Companion[]; guest_options:Guest[];
  busy:boolean; error:string; can_retry:boolean; has_older:boolean;
};

async function exchange<T>(path:string, fields?:object):Promise<T> {
  const response = await fetch(path, fields ? {
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body:JSON.stringify({request_id:requestId(), ...fields}),
  } : undefined);
  if (response.status === 401) window.dispatchEvent(new Event("ember-session-expired"));
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "聊天请求失败");
  return result as T;
}

/** State of the side-conversation channel; shared by the log and the composer. */
export function useCompanionChat(roomId:string|undefined, roomRevision:number|undefined) {
  const path = roomId ? `/api/rooms/${roomId}/companion-chat` : "";
  const [channel, setChannel] = useState<Channel>();
  const [earlier, setEarlier] = useState<Message[]>([]);
  const [hasEarlier, setHasEarlier] = useState<boolean>();
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const seq = useRef(0);

  // A different campaign starts from a clean channel.
  useEffect(() => {
    seq.current++;
    setChannel(undefined); setEarlier([]); setHasEarlier(undefined); setError("");
  }, [path]);

  const refresh = useCallback(async () => {
    if (!path) return;
    const ticket = ++seq.current;
    try {
      const result = await exchange<Channel>(path);
      if (seq.current === ticket) setChannel(result);
    } catch (e) {
      if (seq.current === ticket) setError((e as Error).message);
    }
  }, [path]);

  useEffect(() => { void refresh(); }, [refresh, roomRevision]);
  useEffect(() => () => {seq.current++;}, []);
  useEffect(() => {
    if (!channel?.busy) return;
    const timer = window.setInterval(() => void refresh(), 1500);
    return () => window.clearInterval(timer);
  }, [channel?.busy, refresh]);

  const latest = channel?.messages ?? [];
  const history = [...earlier.filter(row => row.seq < (latest[0]?.seq ?? Infinity)), ...latest];
  const locked = submitting || !!channel?.busy;

  async function command(fields:object) {
    if (locked || !path) return false;
    setSubmitting(true);
    setError("");
    try {
      await exchange(path, fields);
      await refresh();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setSubmitting(false);
    }
  }

  /** Prepend one older page; returns false when nothing was loaded. */
  async function loadEarlier() {
    if (!history.length || loadingEarlier || !path) return false;
    setLoadingEarlier(true);
    setError("");
    try {
      const page = await exchange<Channel>(`${path}?before=${history[0].seq}`);
      setEarlier(rows => [...page.messages, ...rows]);
      setHasEarlier(page.has_older);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setLoadingEarlier(false);
    }
  }

  return {
    channel, history, error: error || channel?.error || "", locked, loadingEarlier,
    hasOlder: hasEarlier ?? !!channel?.has_older,
    lastSeq: history.at(-1)?.seq ?? 0,
    command, loadEarlier,
  };
}
export type CompanionChatState = ReturnType<typeof useCompanionChat>;

/** The message list, drawn in the same feed area as the adventure log. */
export function ChatLog({chat}:{chat:CompanionChatState}) {
  const log = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [unseen, setUnseen] = useState(false);
  useEffect(() => {
    const pane = log.current;
    if (!pane) return;
    if (follow.current) { pane.scrollTop = pane.scrollHeight; setUnseen(false); }
    else setUnseen(true);
  }, [chat.lastSeq, chat.channel?.busy]);

  async function earlier() {
    const pane = log.current;
    follow.current = false;
    const previousHeight = pane?.scrollHeight ?? 0;
    if (await chat.loadEarlier())
      requestAnimationFrame(() => { if (log.current) log.current.scrollTop += log.current.scrollHeight - previousHeight; });
  }
  function toLatest() {
    follow.current = true;
    setUnseen(false);
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }

  return <div className="feed-wrap">
    <div className="chat-feed" role="log" aria-label="桌外聊天记录" ref={log}
      onScroll={() => {
        const pane = log.current;
        if (!pane) return;
        follow.current = pane.scrollHeight - pane.scrollTop - pane.clientHeight < 48;
        if (follow.current) setUnseen(false);
      }}>
      {chat.hasOlder && <button className="text-button chat-earlier" onClick={() => void earlier()} disabled={chat.loadingEarlier}>加载更早消息</button>}
      {!chat.channel && !chat.error && <p className="muted chat-empty">正在载入聊天…</p>}
      {chat.channel && !chat.history.length && <div className="feed-empty">
        <MessageCircle size={20}/>
        <span>还没有消息，聊点什么吧</span>
      </div>}
      {chat.history.map(row => <article key={row.seq} className={`chat-row ${row.kind}`}>
        <Portrait name={row.name} index={row.kind === "companion" ? 2 : 0} size="sm" companionId={row.companion_id} circle/>
        <div className="chat-bubble">
          <div className="chat-meta"><strong>{row.name}</strong>{row.kind === "topic" && <small>讨论话题</small>}</div>
          <p>{row.text}</p>
        </div>
      </article>)}
      {chat.channel?.busy && <div className="thinking" role="status">
        <span className="typing" aria-hidden="true"><i/><i/><i/></span>
        <span>伙伴正在回复…</span>
      </div>}
    </div>
    {unseen && <button className="new-story" onClick={toLatest}>新消息</button>}
  </div>;
}

/** Invite or remove guest companions; shown in the panel heading. */
export function ChatGuests({chat}:{chat:CompanionChatState}) {
  const [guest, setGuest] = useState("");
  const channel = chat.channel;
  if (!channel || (!channel.guest_options.length && !channel.companions.some(c => c.guest))) return null;
  const visitor = channel.guest_options.find(option => option.profile_id === guest);
  return <details className="chat-guests">
    <summary className="text-button"><UserPlus size={14}/>聊天伙伴</summary>
    <div className="chat-guests-menu">
      {channel.companions.map(c => <div key={c.id} className="chat-guest">
        <Portrait name={c.name} size="sm" companionId={c.id} circle/>
        <span>{c.name}</span>
        {c.guest && <button className="icon-button" aria-label={"移除 " + c.name} title={"移除 " + c.name} disabled={chat.locked}
          onClick={() => void chat.command({op:"leave", companion_id:c.id})}><X size={14}/></button>}
      </div>)}
      {!!channel.guest_options.length && <div className="chat-guest-invite">
        <select aria-label="邀请聊天伙伴" value={guest} onChange={e => setGuest(e.target.value)}>
          <option value="">选择伙伴和模型</option>
          {channel.guest_options.map(option => <option key={option.profile_id} value={option.profile_id}>{option.name} · {option.model}</option>)}
        </select>
        <button className="secondary" disabled={chat.locked || !visitor} onClick={async () => {
          if (visitor && await chat.command({op:"join", companion_id:visitor.companion_id, profile_id:visitor.profile_id})) setGuest("");
        }}>加入频道</button>
      </div>}
    </div>
  </details>;
}

/** The chat composer; same frame as the action composer so switching channels feels like one input. */
export function ChatComposer({chat, submitKey}:{chat:CompanionChatState; submitKey:string}) {
  const [mode, setMode] = useState<"message"|"discuss">("message");
  const [text, setText] = useState("");
  const available = chat.channel?.companions.filter(c => c.available) ?? [];
  const canDiscuss = available.length >= 2;
  const discuss = mode === "discuss" && canDiscuss;
  const ready = !!chat.channel && !chat.locked && !!text.trim();

  async function submit(e?:FormEvent) {
    e?.preventDefault();
    if (!ready) return;
    if (await chat.command({op:discuss ? "discuss" : "message", text:text.trim()})) setText("");
  }

  return <form className="composer chat-composer" onSubmit={submit}>
    <div className="composer-top">
      <div className="character-tabs" role="radiogroup" aria-label="聊天方式">
        <button type="button" role="radio" aria-checked={!discuss} className={!discuss ? "selected" : ""} data-initial="聊" onClick={() => setMode("message")}>发送消息</button>
        <button type="button" role="radio" aria-checked={discuss} className={discuss ? "selected" : ""} data-initial="论" disabled={!canDiscuss}
          title={canDiscuss ? "让伙伴们围绕话题讨论" : "需要至少两位聊天伙伴"} onClick={() => setMode("discuss")}>邀请伙伴讨论</button>
      </div>
      <span className="phase">
        <UsersRound size={12}/>{available.length ? available.map(c => c.name).join("、") : "暂无伙伴在线"}
      </span>
    </div>
    <textarea aria-label={discuss ? "讨论话题" : "聊天消息"} value={text} maxLength={2000} rows={2}
      onChange={e => setText(e.target.value)}
      placeholder={discuss ? "想听她们聊什么？" : "聊点什么…也可以 @ 伙伴"}
      onKeyDown={e => {
        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); void submit(); }
      }}/>
    {chat.error && <p role="alert" className="inline-error chat-error">{chat.error}
      {chat.channel?.can_retry && <button type="button" className="text-button" disabled={chat.locked} onClick={() => void chat.command({op:"retry"})}>重试回复</button>}
    </p>}
    <div className="composer-bottom">
      <span className="chat-note muted">在场伙伴会各自决定是否接话</span>
      <span className="shortcut" aria-hidden="true"><kbd>{submitKey}</kbd><kbd>↵</kbd></span>
      <button className="primary" disabled={!ready}>
        <Send size={15}/>{discuss ? "开始讨论" : "发送"}
      </button>
    </div>
  </form>;
}
