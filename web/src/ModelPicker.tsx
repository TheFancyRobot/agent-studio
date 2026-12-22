import { useEffect, useRef, useState } from "react";
import { api } from "./types";

type Catalog = {
  models: { id: string; name: string }[];
  status: "available" | "unsupported" | "needs_key";
};

export function ModelPicker({
  role,
  provider,
  revision,
  apiKey,
  keepKey,
  ready,
  initial,
  azure,
}: {
  role: string;
  provider: string;
  revision: string;
  apiKey: string;
  keepKey: boolean;
  ready: boolean;
  initial?: string;
  azure: boolean;
}) {
  const [selected, selectModel] = useState(initial ?? "");
  const [catalog, setCatalog] = useState<Catalog>();
  const [error, fail] = useState("");
  const [waiting, setWaiting] = useState(false);
  const request = useRef<AbortController>(null);
  const [filter, search] = useState("");
  const [manual, useManual] = useState(false);

  useEffect(() => {
    setCatalog(undefined);
    fail("");
    setWaiting(false);
    search("");
    return () => request.current?.abort();
  }, [role, provider, revision, apiKey, keepKey]);

  async function load() {
    const controller = new AbortController();
    request.current = controller;
    setWaiting(true);
    fail("");
    try {
      const data = await api<Catalog>(
        "integrations/models",
        { role, provider, revision, key: apiKey, use_saved_key: keepKey },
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
  const listed = models.some((m) => m.id === selected);
  const query = filter.trim().toLowerCase();
  const matches = (m: Catalog["models"][number]) =>
    `${m.name} ${m.id}`.toLowerCase().includes(query);
  const visible = models.filter((m) => m.id === selected || matches(m));
  let message = error;
  if (!message) {
    if (catalog?.status === "unsupported") {
      message = "This provider does not list models for this connection.";
    } else if (catalog?.status === "needs_key") {
      message = "Enter an API key to list models.";
    } else if (catalog && !models.length) {
      message = "The provider returned no models.";
    } else if (query && models.length && !models.some(matches)) {
      message = "No models match the filter.";
    }
  }
  return (
    <div className="space-y-2">
      <p role="status" className="sr-only">
        {waiting
          ? "Loading models…"
          : models.length > 0
            ? `${models.length} models available.`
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
      {!manual && models.length > 12 && (
        <label className="field">
          Filter models
          <input
            className="input"
            type="search"
            value={filter}
            onChange={(e) => search(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.preventDefault();
            }}
          />
        </label>
      )}
      {!models.length || manual ? (
        <label className="field">
          {azure ? "Deployment name" : "Model ID"}
          <input
            name="model"
            className="input"
            required
            maxLength={256}
            value={selected}
            onChange={(e) => selectModel(e.target.value)}
          />
        </label>
      ) : (
        <label className="field">
          Model
          <select
            name="model"
            className="select min-w-0"
            required
            value={selected}
            onChange={(e) => selectModel(e.target.value)}
          >
            <option value="" disabled>
              Choose a model
            </option>
            {selected && !listed && (
              <option value={selected}>{selected}</option>
            )}
            {visible.map(({ id, name }) => (
              <option key={id} value={id}>
                {name === id ? id : `${name} · ${id}`}
              </option>
            ))}
          </select>
        </label>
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
