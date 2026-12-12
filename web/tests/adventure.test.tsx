import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import { AdventureSelect } from "../src/adventure";

test("module selection loads available adventures and preserves an existing selection", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ adventures: [
    { id: "curse-of-strahd", title: "施特拉德的诅咒" },
    { id: "ghosts-of-saltmarsh", title: "盐沼幽魂" },
    { id: "death-house", title: "死亡之屋" },
    { id: "wolves-of-welton", title: "威尔顿之狼" },
    { id: "wild-sheep-chase", title: "追逐野羊" },
    { id: "frozen-sick", title: "冰封之疾" },
    { id: "additional-adventure", title: "新增冒险" },
  ] }) })));
  const container = document.createElement("div");
  const root = createRoot(container);
  const change = vi.fn();
  try {
    await act(async () => { root.render(<AdventureSelect value="death-house" onChange={change} />); });
    const select = container.querySelector("select")!;
    expect(select.value).toBe("death-house");
    expect(container.textContent).toContain("盐沼幽魂（完整合集）");
    for (const identifier of ["wolves-of-welton", "wild-sheep-chase", "death-house", "frozen-sick", "additional-adventure"]) {
      expect(select.querySelector(`option[value="${identifier}"]`)).not.toBeNull();
    }
    await act(async () => {
      select.value = "curse-of-strahd";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(change).toHaveBeenCalledWith("curse-of-strahd");
    expect(container.textContent).toContain("真实模型");
  } finally {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});

test("new D&D parties follow the module starting level and reset manual overrides", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ adventures: [
    { id: "wolves-of-welton", title: "威尔顿之狼", starting_levels: [2, 3] },
    { id: "wild-sheep-chase", title: "追逐野羊", starting_levels: [4, 5] },
  ] }) })));
  function Creation() {
    const [slug, setSlug] = React.useState("");
    const [level, setLevel] = React.useState<number>();
    return <AdventureSelect value={slug} onChange={setSlug} startingLevel={level} onLevelChange={setLevel} />;
  }
  const container = document.createElement("div");
  const root = createRoot(container);
  try {
    await act(async () => root.render(<Creation />));
    const [module, level] = Array.from(container.querySelectorAll("select"));
    const change = (select: HTMLSelectElement, value: string) => act(async () => {
      select.value = value;
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(level.value).toBe("1");
    await change(module, "wolves-of-welton");
    expect(level.value).toBe("2");
    expect(container.textContent).toContain("模组推荐 2–3 级");
    await change(level, "3");
    expect(level.value).toBe("3");
    await change(module, "wild-sheep-chase");
    expect(level.value).toBe("4");
    await change(module, "");
    expect(level.value).toBe("1");
  } finally {
    await act(async () => root.unmount());
    vi.unstubAllGlobals();
  }
});
