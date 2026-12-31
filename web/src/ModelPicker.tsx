import { ChevronDown, Check } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "./types";

type Catalog = {
  models: { id: string; name: string }[];
  status: "available" | "unsupported" | "needs_key";
};

export function ModelPicker({
  role,
  accountName,
  provider,
  revision,
  apiKey,
  keepKey,
  ready,
  initial,
  azure,
  onSelect,
}: {
  role?: string;
  accountName?: string;
  provider: string;
  revision: string;
  apiKey: string;
  keepKey: boolean;
  ready: boolean;
  initial?: string;
  azure: boolean;
  onSelect?: () => void;
}) {
  const [selected, selectModel] = useState(initial ?? "");
  const [catalog, setCatalog] = useState<Catalog>();
  const [error, fail] = useState("");
  const [waiting, setWaiting] = useState(false);
  const request = useRef<AbortController>(null);
  const [manual, useManual] = useState(false);

  useEffect(() => {
    setCatalog(undefined);
    fail("");
    setWaiting(false);
    return () => request.current?.abort();
  }, [role, accountName, provider, revision, apiKey, keepKey]);

  async function load() {
    const controller = new AbortController();
    request.current = controller;
    setWaiting(true);
    fail("");
    try {
      const realtime = provider === "openai-realtime";
      const data = await api<Catalog>(
        realtime ? "accounts/realtime-models" : "integrations/models",
        realtime
          ? keepKey
            ? { account: { provider, name: accountName, revision } }
            : { key: apiKey }
          : { role, provider, revision, key: apiKey, use_saved_key: keepKey },
        "POST",
        false,
        controller.signal,
      );
      if (!controller.signal.aborted) setCatalog(data);
    } catch (e) {
      if (!controller.signal.aborted) {
        setCatalog(undefined);
        fail((e as Error).message);
      }
    } finally {
      if (!controller.signal.aborted) setWaiting(false);
    }
  }

  const models = catalog?.models ?? [];
  let message = error;
  if (!message) {
    if (catalog?.status === "unsupported") {
      message = "This provider does not list models for this connection.";
    } else if (catalog?.status === "needs_key") {
      message = "Enter an API key to list models.";
    } else if (catalog && !models.length) {
      message = "The provider returned no models.";
    }
  }
  return (
    <div className="space-y-2">
      <p role="status" className="sr-only">
        {waiting
          ? "Loading models…"
          : models.length > 0
            ? `${models.length} models loaded.`
            : ""}
      </p>
      {!azure && (
        <button
          className="btn btn-sm"
          type="button"
          disabled={!ready || waiting}
          aria-describedby="lookup-help"
          onClick={load}
        >
          {waiting
            ? "Loading models…"
            : error
              ? "Retry model list"
              : catalog
                ? "Refresh model list"
                : "Load models"}
        </button>
      )}
      {!models.length || manual ? (
        <label className="field">
          {azure ? "Deployment name" : "Model ID"}
          <input
            id="model-input"
            name="model"
            className="input"
            required
            maxLength={256}
            value={selected}
            onChange={(e) => selectModel(e.target.value)}
          />
        </label>
      ) : (
        <ModelList
          models={models}
          selected={selected}
          choose={(id) => {
            if (id !== selected) onSelect?.();
            selectModel(id);
          }}
        />
      )}
      {message && (
        <p role="status" className="muted">
          {message}
        </p>
      )}
      {models.length > 0 && (
        <button
          className="btn btn-sm btn-ghost"
          type="button"
          onClick={() => useManual(!manual)}
        >
          {manual ? "Choose from list" : "Enter model ID manually"}
        </button>
      )}
    </div>
  );
}

function modelLabel({ id, name }: Catalog["models"][number]) {
  return name === id ? id : `${name} · ${id}`;
}

function ModelList({
  models,
  selected,
  choose,
}: {
  models: Catalog["models"];
  selected: string;
  choose: (id: string) => void;
}) {
  const [filter, search] = useState<string | null>(null);
  const [active, highlight] = useState(-1);
  const [limit, show] = useState(80);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const open = filter !== null;
  const current = models.find((m) => m.id === selected);
  const query = filter?.trim().toLowerCase();
  const matches = query
    ? models.filter((m) => modelLabel(m).toLowerCase().includes(query))
    : current
      ? [current, ...models.filter((m) => m !== current)]
      : models;

  function expand() {
    if (!open) {
      search("");
      highlight(current ? 0 : -1);
      show(80);
    }
  }
  function close(id?: string) {
    if (id) choose(id);
    search(null);
  }

  useLayoutEffect(() => {
    const popup = list.current?.parentElement;
    if (!popup) {
      if (document.activeElement === input.current) input.current?.select();
      return;
    }
    const reveal = () => popup.scrollIntoView({ block: "nearest" });
    const observer = new ResizeObserver(reveal);
    observer.observe(popup);
    window.visualViewport?.addEventListener("resize", reveal);
    return () => {
      observer.disconnect();
      window.visualViewport?.removeEventListener("resize", reveal);
    };
  }, [open]);
  useLayoutEffect(() => {
    list.current?.children[active]?.scrollIntoView({ block: "nearest" });
  }, [active, filter]);

  return (
    <div className="relative">
      <input type="hidden" name="model" value={selected} />
      <label className="field">
        Model
        <input
          id="model-input"
          ref={input}
          className="input pr-10"
          role="combobox"
          aria-expanded={open}
          aria-describedby={open ? "model-matches" : undefined}
          aria-controls={open ? "model-options" : undefined}
          aria-autocomplete="list"
          aria-activedescendant={
            open && matches[active] ? "model-" + active : undefined
          }
          placeholder={open ? "Filter models by name or ID" : "Choose a model"}
          value={filter ?? (current ? modelLabel(current) : selected)}
          required={!selected}
          onFocus={expand}
          onClick={expand}
          onBlur={() => close()}
          onChange={(e) => {
            search(e.target.value);
            show(80);
            highlight(0);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (e.key === "Escape" && open) {
              e.preventDefault();
              close();
            } else if (e.key === "Enter") {
              e.preventDefault();
              if (!open) expand();
              else if (matches[active]) close(matches[active].id);
            } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              expand();
              const delta = e.key === "ArrowDown" ? 1 : -1;
              highlight((i) =>
                Math.max(0, Math.min(matches.length - 1, i + delta)),
              );
            }
          }}
        />
      </label>
      <ChevronDown
        className="pointer-events-none absolute right-3 bottom-3"
        aria-hidden="true"
      />
      {open && (
        <div
          className="absolute inset-x-0 z-10 mt-1 flex max-h-[min(17rem,35dvh)] flex-col rounded-field border border-base-300 bg-base-100 shadow-lg"
          onMouseDown={(e) => e.preventDefault()}
        >
          <p
            id="model-matches"
            role="status"
            className="muted px-3 py-2 wrap-anywhere max-h-[14dvh] overflow-y-auto shrink-0"
          >
            {matches.length
              ? `${matches.length} ${matches.length === 1 ? "match" : "matches"}`
              : "No models match"}
            {selected && ` · Selected: ${selected}`}
          </p>
          <ul
            id="model-options"
            role="listbox"
            aria-label="Models"
            ref={list}
            className="overflow-y-auto px-1 pb-1 empty:hidden"
            onScroll={({ currentTarget: el }) => {
              if (el.scrollTop + el.clientHeight >= el.scrollHeight - 40)
                show((n) => n + 80);
            }}
          >
            {matches.slice(0, Math.max(limit, active + 1)).map((m, i) => (
              <li
                key={m.id}
                role="option"
                id={"model-" + i}
                aria-selected={m.id === selected}
                aria-setsize={matches.length}
                aria-posinset={i + 1}
                className={
                  "flex items-center justify-between gap-2 cursor-pointer rounded-field px-3 py-2 wrap-anywhere hover:bg-base-200 " +
                  (active === i ? "selected" : "")
                }
                onClick={() => close(m.id)}
              >
                {modelLabel(m)}
                {m.id === selected && <Check aria-hidden="true" />}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
