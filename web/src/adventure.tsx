import React, { useEffect, useState } from "react";
import { Hint } from "./ui";

const names: Record<string, string> = {
  "lost-mine-of-phandelver": "凡戴尔的失落矿坑",
  "sunless-citadel": "暗无天日（无光城堡）",
  "curse-of-strahd": "施特拉德的诅咒",
  "ghosts-of-saltmarsh": "盐沼幽魂（完整合集）",
  "wolves-of-welton": "威尔顿之狼",
  "wild-sheep-chase": "追逐野羊",
  "death-house": "死亡之屋（独立冒险）",
  "frozen-sick": "冰封之疾",
};

export function AdventureSelect({ value, onChange, disabled = false, ruleset = "dnd2024", startingLevel, onLevelChange }: {
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  ruleset?: string;
  startingLevel?: number;
  onLevelChange?: (level?: number) => void;
}) {
  const [items, setItems] = useState<{ id: string; title: string; starting_levels?: number[] }[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    setError("");
    setLoading(true);
    fetch("/api/library/adventures" + (ruleset === "dnd2024" ? "" : "?ruleset=" + encodeURIComponent(ruleset)))
      .then(async (response) => {
        if (!response.ok) throw Error("模组列表加载失败，请关闭后重试。");
        const data = await response.json();
        if (!Array.isArray(data.adventures)) throw Error("模组列表暂不可用。");
        if (active) setItems(data.adventures);
      })
      .catch((error: Error) => { if (active) setError(error.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [ruleset]);
  const levels = items.find(item => item.id === value)?.starting_levels ?? [];
  return <>
    <label>
      冒险模组
      <select value={value} onChange={(event) => { onLevelChange?.(undefined); onChange(event.target.value); }} disabled={disabled || loading || !!error}>
        <option value="">自定义冒险</option>
        {value && !items.some((item) => item.id === value) && <option value={value}>{names[value] || value}</option>}
        {items.map((item) => <option key={item.id} value={item.id}>{names[item.id] || item.title}</option>)}
      </select>
    </label>
    {onLevelChange && ruleset === "dnd2024" && <>
      <label>
        队伍起始等级
        <select value={startingLevel ?? levels[0] ?? 1} disabled={disabled}
          onChange={event => onLevelChange(Number(event.target.value))}>
          {Array.from({ length: 20 }, (_, i) => i + 1).map(level =>
            <option key={level} value={level}>{level} 级{levels.includes(level) ? " · 模组推荐" : ""}</option>)}
        </select>
      </label>
      <Hint>{value === "curse-of-strahd" ? "从死亡之屋开始选 1 级，跳过序章可选 3 级。"
        : levels.length ? `模组推荐 ${levels.join("–")} 级开局。` : ""}
        真人和 AI 队友按同一等级建卡，起始经验取该等级最低值。</Hint>
    </>}
    {loading && <Hint>正在加载本地模组…</Hint>}
    {error && <Hint tone="warn">{error}</Hint>}
    {value && <Hint>{ruleset === "coc7" ? "KP 会按场景查询所选英文模组。需要真实模型并开启工具调用。" : "DM 将参考所选模组主持。需要真实模型并开启工具调用；角色使用 2024 规则，模组保留原版内容。"}</Hint>}
  </>;
}

type Entry = {id: string; title: string; locator?: {kind: string; page?: number}; text?: string};
type Assets = {id: string; title: string; kind: string}[];

export function AdventureLibrary({roomId, collection}: {roomId: string; collection: string}) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [assets, setAssets] = useState<Assets>([]);
  const [results, setResults] = useState<Entry[] | null>(null);
  const [opened, setOpened] = useState<Entry | null>(null);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const base = "/api/rooms/" + roomId + "/library";
  useEffect(() => {
    const request = new AbortController();
    fetch(base + "/adventure", {signal: request.signal})
      .then(async response => {
        if (!response.ok) throw Error("模组资料加载失败");
        const data = await response.json();
        setEntries(data.contents);
        setAssets(data.assets);
      })
      .catch((failure: Error) => { if (failure.name !== "AbortError") setError(failure.message); });
    return () => request.abort();
  }, [base]);

  async function search(event: React.FormEvent) {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(base + "/search?" + new URLSearchParams({q: query.trim(), collection_id: collection}));
      if (!response.ok) throw Error("检索失败，请重试");
      const data = await response.json();
      setResults(data.results);
      setOpened(null);
    } catch (failure) {
      setError((failure as Error).message);
    } finally { setBusy(false); }
  }

  async function open(entry: Entry) {
    setError("");
    if (entry.text) { setOpened(entry); return; }
    try {
      const response = await fetch(base + "/documents/" + encodeURIComponent(entry.id));
      if (!response.ok) throw Error("无法读取该段原文");
      setOpened(await response.json());
    } catch (failure) { setError((failure as Error).message); }
  }

  const pdf = assets.find(asset => asset.kind === "source_pdf");
  return <div className="adventure-library">
    <form onSubmit={search}>
      <label>检索所选模组<input value={query} onChange={event => setQuery(event.target.value)} maxLength={200} placeholder="章节、地点、NPC 或线索关键词" /></label>
      <div className="coc-actions">
        <button className="primary" disabled={busy || !query.trim()}>查询</button>
        {results && <button type="button" className="secondary" onClick={() => {setResults(null); setOpened(null);}}>返回目录</button>}
      </div>
    </form>
    {error && <p role="alert">{error}</p>}
    <div className="coc-actions">{assets.map(asset => <a key={asset.id} className="secondary" href={base + "/assets/" + encodeURIComponent(asset.id)} target="_blank" rel="noreferrer">{asset.title}</a>)}</div>
    {opened && <section className="coc-panel">
      <h3>{opened.title}{opened.locator?.page && ` · 原件第 ${opened.locator.page} 页`}</h3>
      {pdf && opened.locator?.page && <a className="text-button" href={base + "/assets/" + encodeURIComponent(pdf.id) + "#page=" + opened.locator.page} target="_blank" rel="noreferrer">打开原件对应页</a>}
      <p className="preserve">{opened.text}</p>
    </section>}
    {results?.length === 0 && <p>这个模组里没有找到相关段落。</p>}
    <ul>{(results || entries).map(item => <li key={item.id}>
      <button type="button" className="text-button" onClick={() => open(item)}>
        {item.title}{item.locator?.page && ` · 第 ${item.locator.page} 页`}
      </button>
    </li>)}</ul>
  </div>;
}
