import { useState, type Ref } from "react";
import { useWorkspaceDraft, type WorkspaceDraft } from "./useWorkspaceDraft";
import {
  ArrowUpRight,
  FileText,
  FolderGit2,
  Plus,
  RefreshCw,
} from "lucide-react";
import { FileDiff, FormResult, Modal, Seg } from "./editor";
import { AddWorkspace } from "./AddWorkspace";
import {
  WorkspaceAccess,
  type Checkout,
  type Action,
  workspaceUrl,
} from "./WorkspaceAccess";
import { api } from "./types";
import { useFileData } from "./useFileData";
import { GitChanges } from "./GitChanges";

type Resource = {
  provider: string;
  environment: string;
  kind: string;
  id: string;
  path: string;
  branch?: string;
  read_only: boolean;
};
type Destination = Pick<Resource, "provider" | "environment" | "kind"> & {
  directory: string;
  formats: string[];
};
type Catalog = {
  configured: boolean;
  edit_revision: string;
  resources: Resource[];
  destinations: Destination[];
};
type Preview = {
  path: string;
  diff: string;
  missing: string[];
  preview_revision: string;
};

export function Workspaces({
  checkout,
  close,
  draftRef,
}: {
  checkout?: string;
  close: () => void;
  draftRef: Ref<WorkspaceDraft>;
}) {
  const [view, choose] = useState("Checkouts");
  const [version, refresh] = useState(0);
  const [saved, report] = useState("");
  const [query, search] = useState("");
  const [adding, setAdding] = useState(false);
  const [recent, setRecent] = useState("");
  function reload(message = "") {
    refresh((v) => v + 1);
    report(message);
  }
  return (
    <Modal title="Workspaces" close={close}>
      <div className="p-4 space-y-4 wrap-anywhere">
        <div className="flex flex-wrap items-center gap-2">
          {checkout ? (
            <Seg
              values={["Checkouts", "Resources", "Git"]}
              current={view}
              choose={(v) => {
                search("");
                report("");
                choose(v);
              }}
            />
          ) : (
            <strong>Git checkouts</strong>
          )}
          <button
            className="btn btn-ghost btn-sm ml-auto"
            onClick={() => reload()}
            aria-label="Refresh list"
          >
            <RefreshCw />
          </button>
          {view === "Checkouts" && (
            <button
              className="btn btn-primary btn-sm"
              onClick={() => setAdding(true)}
            >
              <Plus /> Add workspace
            </button>
          )}
        </div>
        <input
          className="input w-full"
          type="search"
          aria-label={
            view === "Git" ? "Find changed files" : "Find " + view.toLowerCase()
          }
          placeholder={
            view === "Checkouts"
              ? "Find by name or ID"
              : view === "Git"
                ? "Filter changed files"
                : "Filter by path, provider or environment"
          }
          value={query}
          onChange={(e) => {
            search(e.target.value);
            report("");
          }}
        />
        {saved && (
          <FormResult>
            <span className="whitespace-pre-wrap">{saved}</span>
          </FormResult>
        )}
        {view === "Checkouts" ? (
          <Checkouts
            key={version}
            draftRef={draftRef}
            query={query.trim().toLowerCase()}
            recent={recent}
          />
        ) : view === "Git" ? (
          <GitChanges
            key={version}
            query={query.trim().toLowerCase()}
            draftRef={draftRef}
            done={reload}
          />
        ) : (
          <Resources
            key={version}
            draftRef={draftRef}
            query={query.trim().toLowerCase()}
            saved={(path) => reload("Saved " + path + " in this checkout.")}
          />
        )}
        {adding && (
          <AddWorkspace
            draftRef={draftRef}
            close={() => setAdding(false)}
            added={({ id, name }) => {
              setAdding(false);
              setRecent(id);
              search("");
              refresh((v) => v + 1);
              report("Added " + name + ". Choose Open to finish setup.");
            }}
          />
        )}
      </div>
    </Modal>
  );
}

function Checkouts({
  query,
  recent,
  draftRef,
}: {
  query: string;
  recent: string;
  draftRef: Ref<WorkspaceDraft>;
}) {
  const { data, error } = useFileData<Checkout[]>("workspaces?browser=true");
  const [selected, select] = useState<{ row: Checkout; action: Action }>();
  const [busy, setBusy] = useState(false);
  const [problem, fail] = useState("");

  async function access(row: Checkout, action: Action, fields?: FormData) {
    if (row.port && !row.id) return location.assign(workspaceUrl(row.port));
    select({ row, action });
    fail("");
    setBusy(true);
    try {
      const result = await api<
        { port: number } | { step: "create" | "unlock" }
      >(
        action === "close" ? "workspaces/close" : "workspaces/open",
        action === "close"
          ? { id: row.id }
          : { id: row.id, action, ...Object.fromEntries(fields ?? []) },
      );
      if ("step" in result) return select({ row, action: result.step });
      const url = workspaceUrl(result.port);
      select(undefined);
      if (action === "close") location.replace(url);
      else location.assign(url);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (error) return <FormResult role="alert">{error}</FormResult>;
  if (!data) return <FormResult>Loading checkouts…</FormResult>;
  const matches = data
    .filter((row) => (row.name + " " + row.id).toLowerCase().includes(query))
    .sort(
      (a, b) =>
        (recent ? Number(b.id === recent) - Number(a.id === recent) : 0) ||
        Number(b.current) - Number(a.current) ||
        Number(!!b.port) - Number(!!a.port) ||
        a.name.localeCompare(b.name),
    );
  return (
    <>
      <ul className="divide-y divide-base-300">
        {matches.map((row) => (
          <li key={row.id} className="py-3">
            <div className="flex flex-wrap items-center gap-2">
              <FolderGit2 />
              <div className="min-w-0 flex-1 basis-36">
                <strong className="whitespace-pre-wrap">{row.name}</strong>
                <div className="muted font-mono">{row.id.slice(0, 8)}</div>
              </div>
              {row.current ? (
                <>
                  <span className="text-primary font-semibold">Current</span>
                  {row.can_close && (
                    <button
                      className="btn btn-sm"
                      onClick={() => select({ row, action: "close" })}
                    >
                      Close workspace
                    </button>
                  )}
                </>
              ) : (
                <div className="flex flex-wrap items-center gap-2 ml-auto">
                  {row.port ? (
                    <a
                      className="btn btn-ghost btn-sm"
                      rel="noreferrer"
                      target="_blank"
                      href={workspaceUrl(row.port)}
                      aria-label={"Open " + row.name + " in a new tab"}
                    >
                      Open tab <ArrowUpRight />
                    </a>
                  ) : (
                    <span className="muted">Stopped</span>
                  )}
                  <button
                    className="btn btn-sm"
                    aria-label={(row.port ? "Switch to " : "Open ") + row.name}
                    onClick={() => access(row, "open")}
                  >
                    {row.port ? "Switch" : "Open"}
                  </button>
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
      {!matches.length && (
        <p>
          {query
            ? "No matching checkouts."
            : "Add a local or remote Git repository to get started."}
        </p>
      )}
      <p className="muted">
        Switching leaves other workspaces running and unlocked.{" "}
        <a
          className="link link-primary"
          target="_blank"
          rel="noreferrer"
          href="https://thefancyrobot.github.io/agent-studio/guides/workspaces/"
        >
          Workspace guide
        </a>
      </p>
      {selected && (
        <WorkspaceAccess
          {...selected}
          draftRef={draftRef}
          busy={busy}
          error={problem}
          submit={(fields) => access(selected.row, selected.action, fields)}
          close={() => {
            select(undefined);
            fail("");
          }}
        />
      )}
    </>
  );
}

function Resources({
  query,
  saved,
  draftRef,
}: {
  query: string;
  draftRef: Ref<WorkspaceDraft>;
  saved: (path: string) => void;
}) {
  const { data, error } = useFileData<Catalog>("resources");
  const [selected, select] = useState<Resource | "new">();
  if (error) return <FormResult role="alert">{error}</FormResult>;
  if (!data) return <FormResult>Loading files…</FormResult>;
  if (!data.configured)
    return (
      <p>
        Review and save studio.config.yml with{" "}
        <code>ags workspace inspect</code> to open provider files.
      </p>
    );
  const matches = data.resources.filter((row) =>
    [row.path, row.provider, row.environment, row.kind, row.branch]
      .join(" ")
      .toLowerCase()
      .includes(query),
  );
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3>Provider files · {matches.length}</h3>
        {!!data.destinations.length && (
          <button className="btn btn-sm" onClick={() => select("new")}>
            <Plus />
            New resource
          </button>
        )}
      </div>
      {!matches.length && (
        <p>
          {query
            ? "No matching files."
            : "No provider files yet. Check the resource paths in studio.config.yml."}
        </p>
      )}
      <ul className="divide-y divide-base-300">
        {matches.map((row) => (
          <li key={row.path}>
            <button className="row" onClick={() => select(row)}>
              <FileText />
              <span className="min-w-0">
                <span className="block muted">
                  {[
                    row.provider,
                    row.environment,
                    row.kind,
                    row.branch,
                    row.read_only && "Read only",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </span>
                <span className="block font-mono text-sm">{row.path}</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
      {selected && (
        <ResourceEditor
          catalog={data}
          draftRef={draftRef}
          row={selected === "new" ? undefined : selected}
          close={() => select(undefined)}
          saved={saved}
        />
      )}
    </>
  );
}

function ResourceEditor({
  catalog,
  row,
  close,
  saved,
  draftRef,
}: {
  catalog: Catalog;
  draftRef: Ref<WorkspaceDraft>;
  row?: Resource;
  close: () => void;
  saved: (path: string) => void;
}) {
  const [index, choose] = useState(0);
  const [id, identify] = useState("");
  const [format, setFormat] = useState("");
  const [draft, write] = useState<string>();
  const [preview, review] = useState<Preview>();
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const { edit_revision, destinations } = catalog;
  const destination = destinations[index];
  const extension = format || destination?.formats[0];
  const { data, error: readError } = useFileData<{ source: string }>(
    row
      ? "resources/source?" +
          new URLSearchParams({ path: row.path, edit_revision })
      : "",
  );
  const original = data?.source ?? "";
  const source = draft ?? original;
  const dirty =
    source !== original ||
    id !== "" ||
    index !== 0 ||
    extension !== destinations[0]?.formats[0];
  const canLeave = useWorkspaceDraft(
    draftRef,
    busy,
    dirty,
    "Discard unsaved resource changes?",
  );

  async function submit() {
    wait(true);
    fail("");
    const target = row
      ? row.path
      : {
          provider: destination.provider,
          environment: destination.environment,
          kind: destination.kind,
          extension,
          id,
        };
    const edit = { edit_revision, target, source };
    try {
      if (preview) {
        await api(
          "resources",
          { ...edit, preview_revision: preview.preview_revision },
          "PUT",
        );
        saved(preview.path);
      } else {
        review(await api<Preview>("resources/preview", edit));
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <Modal
      title={
        preview ? "Review resource changes" : (row?.path ?? "New resource")
      }
      busy={busy}
      close={() => {
        if (canLeave()) close();
      }}
    >
      <fieldset disabled={busy} className="min-w-0 p-4 space-y-4 wrap-anywhere">
        {readError ? (
          <FormResult role="alert">{readError}</FormResult>
        ) : row && !data ? (
          <FormResult>Opening file…</FormResult>
        ) : preview ? (
          <>
            <h3>{preview.path}</h3>
            {preview.missing.length > 0 && (
              <p className="text-warning">
                Missing in this environment · {preview.missing.join(", ")}
              </p>
            )}
            <FileDiff diff={preview.diff} />
            <p className="muted">
              This changes local files only. Review the changes before
              committing or deploying.
            </p>
          </>
        ) : (
          <>
            {row ? (
              <p className="muted">
                {[
                  row.provider,
                  row.environment,
                  row.kind,
                  row.branch,
                  row.read_only && "Read only",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            ) : (
              <>
                <label className="field">
                  Provider, environment and resource
                  <select
                    className="select min-w-0"
                    value={index}
                    onChange={(e) => {
                      choose(Number(e.target.value));
                      setFormat("");
                    }}
                  >
                    {destinations.map((d, i) => (
                      <option key={i} value={i}>
                        {[d.provider, d.environment, d.kind].join(" · ")}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="grid gap-3 sm:grid-cols-[1fr_8rem]">
                  <label className="field">
                    Resource ID
                    <input
                      className="input"
                      value={id}
                      maxLength={80}
                      onChange={(e) => identify(e.target.value)}
                      placeholder="repair-desk"
                    />
                  </label>
                  <label className="field">
                    Format
                    <select
                      className="select"
                      value={extension}
                      onChange={(e) => setFormat(e.target.value)}
                    >
                      {destination.formats.map((f) => (
                        <option key={f}>{f}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <p className="muted font-mono">
                  {destination.directory}/{id || "…"}
                  {extension}
                </p>
              </>
            )}
            <label className="field">
              File contents
              <textarea
                className="textarea font-mono leading-relaxed min-h-56"
                readOnly={row?.read_only}
                spellCheck={false}
                value={source}
                onChange={(e) => write(e.target.value)}
                maxLength={1024000}
              />
            </label>
            {!row?.read_only && (
              <p className="muted">
                Keep secrets out of Git. Preview checks the local file format.
                The provider may require additional fields.
              </p>
            )}
          </>
        )}
        {error && <FormResult role="alert">{error}</FormResult>}
        {!row?.read_only && !readError && (!row || data) && (
          <div className="flex flex-wrap gap-2 justify-end">
            {preview && (
              <button
                className="btn"
                onClick={() => {
                  review(undefined);
                  fail("");
                }}
              >
                Back to editor
              </button>
            )}
            <button
              className="btn btn-primary"
              disabled={source === original || (!row && !id.trim())}
              onClick={submit}
            >
              {busy ? "Working…" : preview ? "Save changes" : "Preview changes"}
            </button>
          </div>
        )}
      </fieldset>
    </Modal>
  );
}
