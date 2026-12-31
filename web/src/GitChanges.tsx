import { useState, type Ref } from "react";
import { api } from "./types";
import { useWorkspaceDraft, type WorkspaceDraft } from "./useWorkspaceDraft";
import { GitBranch } from "lucide-react";
import { FileDiff, FormResult, Modal } from "./editor";
import { useFileData } from "./useFileData";

type Change = {
  path: string;
  staged: string | null;
  unstaged: string | null;
  conflict: boolean;
  modes: string[];
};
type Status = {
  branch: string | null;
  remote: { name: string; url: string } | null;
  commit: string | null;
  upstream: string | null;
  ahead: number | null;
  behind: number | null;
  files: Change[];
  hidden: number;
  conflicts: number;
  revision: string;
};

const names: Record<string, string> = {
  A: "added",
  M: "modified",
  D: "deleted",
  T: "type changed",
  "?": "new",
};

type Actions = {
  draftRef: Ref<WorkspaceDraft>;
  done: (message: string) => void;
};
type Selection = Change | "Commit files" | "Branches" | "Remote";
export function GitChanges({ query, ...actions }: { query: string } & Actions) {
  const { data, error, setData } = useFileData<Status>("git");
  const [selected, select] = useState<Selection>();
  if (error) return <FormResult role="alert">{error}</FormResult>;
  if (!data) return <FormResult>Reading Git status…</FormResult>;
  const files = data.files.filter((f) => f.path.toLowerCase().includes(query));
  return (
    <>
      <div className="space-y-1">
        <h3 className="flex items-center gap-2">
          <GitBranch className="shrink-0" size={18} />
          {data.branch ?? "Detached HEAD"}
          <code className="muted text-sm">
            {data.commit?.slice(0, 9) ?? "No commits"}
          </code>
        </h3>
        {data.upstream && (
          <p className="muted">
            {data.upstream} ·{" "}
            {data.ahead !== null && data.behind !== null
              ? `${data.ahead} ahead · ${data.behind} behind`
              : "Tracking information unavailable"}
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <button
          className="btn btn-sm"
          onClick={() => select("Branches")}
          disabled={!data.commit || !!data.conflicts}
        >
          Branches
        </button>
        <button
          className="btn btn-sm btn-primary"
          disabled={
            !data.branch ||
            !!data.conflicts ||
            !data.files.some((f) => f.staged)
          }
          onClick={() => select("Commit files")}
        >
          Commit files
        </button>
        {data.remote && (
          <button
            className="btn btn-sm"
            onClick={() => select("Remote")}
            disabled={!data.branch || !data.commit || !!data.conflicts}
          >
            Remote
          </button>
        )}
      </div>
      {!data.remote && (
        <p className="muted text-sm">
          To fetch, pull or push, reopen with <code>--git-remote NAME</code>.
        </p>
      )}
      {!data.branch && (
        <p className="muted">Create a branch before committing.</p>
      )}
      {data.conflicts > 0 && (
        <p className="text-warning">
          Resolve {data.conflicts} conflicted{" "}
          {data.conflicts === 1 ? "file" : "files"} in your Git client, then
          refresh.
        </p>
      )}
      {data.hidden > 0 && (
        <p className="muted">
          {data.hidden} excluded {data.hidden === 1 ? "change" : "changes"}.
          Review hidden, linked or unsupported paths in your Git client.
        </p>
      )}
      {!files.length ? (
        <p>
          {query
            ? "No matching changes."
            : data.hidden
              ? "No other changes."
              : "Working tree clean."}
        </p>
      ) : (
        <ul className="divide-y divide-base-300">
          {files.map((file) => (
            <li key={file.path}>
              <button
                className="row"
                onClick={() => select(file)}
                disabled={file.conflict}
              >
                <span className="min-w-0">
                  <span className="block font-mono text-sm whitespace-pre-wrap">
                    {file.path}
                  </span>
                  <span className="block muted">
                    {file.conflict
                      ? "Conflict"
                      : [
                          file.staged && "Staged · " + names[file.staged],
                          file.unstaged && "Unstaged · " + names[file.unstaged],
                        ]
                          .filter(Boolean)
                          .join(" / ")}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {selected && (
        <GitDialog
          selection={selected}
          state={data}
          setStatus={setData}
          close={() => select(undefined)}
          {...actions}
        />
      )}
    </>
  );
}

type Apply = (path: string, body: unknown, message: string) => void;
function Review({
  file,
  revision,
  apply,
}: {
  file: Change;
  revision: string;
  apply: Apply;
}) {
  const { data, error } = useFileData<{
    staged?: string;
    unstaged?: string;
    file_revision: string;
  }>("git/diff?" + new URLSearchParams({ path: file.path, revision }));
  if (error)
    return (
      <div className="p-4">
        <FormResult role="alert">{error}</FormResult>
      </div>
    );
  if (!data)
    return (
      <div className="p-4">
        <FormResult>Reading changes…</FormResult>
      </div>
    );
  return (
    <div className="p-4 space-y-4 wrap-anywhere">
      {(["staged", "unstaged"] as const).map(
        (side, i) =>
          data[side] !== undefined && (
            <section
              className="space-y-2"
              aria-label={side === "staged" ? "Staged" : "Unstaged"}
              key={side}
            >
              <h3>
                {side === "staged" ? "Staged" : "Unstaged"} ·{" "}
                {names[file[side]!]}
              </h3>
              {file[side] !== "?" && file.modes[i] !== file.modes[i + 1] && (
                <p className="muted">
                  Mode {file.modes[i]} → {file.modes[i + 1]}
                </p>
              )}
              {data[side] ? (
                <FileDiff diff={data[side].replaceAll("\r", "␍")} />
              ) : (
                <p>No text changes.</p>
              )}
              <button
                className="btn btn-sm"
                onClick={() => {
                  const stage = side === "unstaged";
                  if (
                    file.staged &&
                    file.unstaged &&
                    !window.confirm(
                      stage
                        ? "Replace the staged version? Your working file will stay in place."
                        : "Unstage this file and discard the staged version? Your working file will stay in place.",
                    )
                  )
                    return;
                  apply(
                    "index",
                    {
                      action: stage ? "stage" : "unstage",
                      path: file.path,
                      revision,
                      file_revision: data.file_revision,
                    },
                    (stage ? "Staged " : "Unstaged ") + file.path,
                  );
                }}
              >
                {side === "staged" ? "Unstage file" : "Stage file"}
              </button>
            </section>
          ),
      )}
    </div>
  );
}

type Comparison = {
  revision: string;
  preview_revision: string;
  action: "pull" | "push" | null;
  local: string;
  remote: string | null;
  paths: string[];
  ahead: number;
  behind: number;
};

function Remote({
  state,
  plan,
  apply,
}: {
  state: Status;
  plan?: Comparison;
  apply: Apply;
}) {
  const dirty = !!(state.files.length || state.hidden);
  return (
    <div className="p-4 space-y-4 wrap-anywhere">
      <h3>
        {state.remote?.name} · {state.branch}
      </h3>
      <p className="font-mono text-sm whitespace-pre-wrap">
        {state.remote?.url}
      </p>
      {!plan && (
        <p className="muted">
          Fetch checks this branch with your Git credentials. It leaves working
          files in place.
        </p>
      )}
      <button className="btn" onClick={() => apply("fetch", undefined, "")}>
        Fetch branch
      </button>
      {plan && (
        <>
          <h3 role="status">
            {plan.ahead} ahead · {plan.behind} behind
          </h3>
          <p>
            Local <code>{plan.local}</code>
          </p>
          <p>
            Remote <code>{plan.remote ?? "New branch"}</code>
          </p>
          {!plan.action ? (
            <p>
              {plan.ahead
                ? "History diverged. Reconcile the branches in your Git client and refresh."
                : "The branches match."}
            </p>
          ) : (
            <>
              <details open>
                <summary className="cursor-pointer">
                  Paths in these commits ({plan.paths.length})
                </summary>
                <ul
                  className="max-h-52 overflow-auto font-mono text-sm whitespace-pre-wrap"
                  tabIndex={0}
                  aria-label="Changed paths"
                >
                  {plan.paths.map((path) => (
                    <li key={path}>{path}</li>
                  ))}
                </ul>
              </details>
              {plan.action === "pull" ? (
                <p>
                  {dirty
                    ? "Commit or move pending changes, then refresh."
                    : "Pull advances this branch and updates the checkout. No automatic stash or conflict resolution."}
                </p>
              ) : (
                <p>
                  Push sends these commits only. Check their history for
                  secrets. The remote may run CI or deploy.
                </p>
              )}
              <button
                className="btn btn-primary"
                disabled={dirty && plan.action === "pull"}
                onClick={() =>
                  apply(
                    "transfer",
                    {
                      action: plan.action,
                      revision: plan.revision,
                      preview_revision: plan.preview_revision,
                    },
                    plan.action === "pull"
                      ? "Pulled through "
                      : "Pushed through ",
                  )
                }
              >
                {plan.action === "pull"
                  ? "Pull branch"
                  : plan.remote
                    ? "Push branch"
                    : "Publish branch"}
              </button>
            </>
          )}
        </>
      )}
    </div>
  );
}

type CommitPreview = {
  files: { path: string; diff: string; modes: string[] }[];
  preview_revision: string;
};
function GitDialog({
  state,
  setStatus,
  selection,
  close,
  draftRef,
  done,
}: Actions & {
  state: Status;
  setStatus: (status: Status) => void;
  selection: Selection;
  close: () => void;
}) {
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [text, write] = useState("");
  const [paths, choose] = useState<string[]>([]);
  const [preview, review] = useState<CommitPreview>();
  const [plan, compare] = useState<Comparison>();
  const { revision, branch } = state;
  const branches = useFileData<Record<string, string>>(
    selection === "Branches" ? "git/branches" : "",
  );
  const canLeave = useWorkspaceDraft(
    draftRef,
    busy,
    !!text || !!paths.length,
    "Discard unsaved Git changes in this form?",
  );
  async function refreshStatus() {
    const current = await api<Status>("git");
    setStatus(current);
    return current;
  }
  async function apply(path: string, body: unknown, message: string) {
    wait(true);
    fail("");
    try {
      if (path === "fetch") {
        // A failed request may already have advanced the tracking ref.
        const current = error ? await refreshStatus() : state;
        if (
          current.branch !== branch ||
          current.commit !== state.commit ||
          current.remote?.url !== state.remote?.url ||
          current.remote?.name !== state.remote?.name
        ) {
          throw new Error(
            "Git changed. Check the current branch and remote before fetching again.",
          );
        }
        const result = await api<Comparison>("git/fetch", {
          revision: current.revision,
        });
        if (
          result.revision !== current.revision &&
          (await refreshStatus()).revision !== result.revision
        ) {
          throw new Error(
            "Git changed while fetching. Review the branch and fetch again.",
          );
        }
        compare(result);
      } else if (path === "commit/preview") {
        review(await api<CommitPreview>("git/" + path, body));
      } else {
        const result = await api<{ commit?: string }>("git/" + path, body);
        done(message + (result.commit?.slice(0, 9) ?? ""));
      }
    } catch (e) {
      compare(undefined);
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  const commit = { paths, revision, message: text };
  const atLimit = paths.length >= 100;
  return (
    <Modal
      title={
        preview
          ? "Review commit"
          : typeof selection === "string"
            ? selection
            : selection.path
      }
      busy={busy}
      close={() => {
        if (canLeave()) close();
      }}
    >
      <fieldset disabled={busy} className="min-w-0">
        {typeof selection !== "string" ? (
          <Review file={selection} revision={revision} apply={apply} />
        ) : selection === "Remote" ? (
          <Remote state={state} plan={plan} apply={apply} />
        ) : selection === "Branches" ? (
          <div className="p-4 space-y-4 wrap-anywhere">
            <p>
              Current · {branch ?? "Detached HEAD"} ·{" "}
              {state.commit?.slice(0, 9)}
            </p>
            <label className="field">
              New branch name
              <input
                className="input"
                value={text}
                maxLength={240}
                placeholder="review/desk"
                onChange={(e) => write(e.target.value)}
              />
            </label>
            <button
              className="btn btn-primary"
              disabled={!text.trim()}
              onClick={() =>
                apply(
                  "branches",
                  { name: text, revision },
                  "Created and switched to " + text,
                )
              }
            >
              Create branch
            </button>
            <h3>Local branches</h3>
            {!!(state.files.length || state.hidden) && (
              <p className="muted">
                Commit or move pending changes to switch to an existing branch.
              </p>
            )}
            {branches.error ? (
              <FormResult role="alert">{branches.error}</FormResult>
            ) : !branches.data ? (
              <FormResult>Reading branches…</FormResult>
            ) : (
              <ul>
                {Object.entries(branches.data).map(([name, target]) => (
                  <li key={name}>
                    <button
                      className="row"
                      disabled={
                        name === branch ||
                        !!state.files.length ||
                        !!state.hidden ||
                        !!text
                      }
                      onClick={() => {
                        if (
                          window.confirm(
                            "Switch to " +
                              name +
                              " at " +
                              target.slice(0, 9) +
                              "?",
                          )
                        )
                          apply(
                            "branches",
                            { name, target, revision },
                            "Switched to " + name,
                          );
                      }}
                    >
                      {name} · {target.slice(0, 9)}{" "}
                      {branch === name ? "· Current" : ""}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <div className="p-4 space-y-4 wrap-anywhere">
            <p>
              Commit to <strong>{branch}</strong> · {paths.length} selected
            </p>
            {preview ? (
              <>
                <p className="whitespace-pre-wrap">{text}</p>
                {preview.files.map((f) => (
                  <section className="space-y-2" key={f.path}>
                    <h3 className="whitespace-pre-wrap">{f.path}</h3>
                    {f.modes[0] !== f.modes[1] && (
                      <p className="muted">
                        Mode {f.modes[0]} → {f.modes[1]}
                      </p>
                    )}
                    {f.diff ? (
                      <FileDiff diff={f.diff.replaceAll("\r", "␍")} />
                    ) : (
                      <p>No text changes.</p>
                    )}
                  </section>
                ))}
                <p className="muted">
                  Only these staged versions go into the commit. Other staged
                  files stay staged. Nothing is pushed.
                </p>
                <div className="flex flex-wrap justify-end gap-2">
                  <button
                    className="btn"
                    onClick={() => {
                      review(undefined);
                      fail("");
                    }}
                  >
                    Back to selection
                  </button>
                  <button
                    className="btn btn-primary"
                    onClick={() =>
                      apply(
                        "commit",
                        {
                          ...commit,
                          preview_revision: preview.preview_revision,
                        },
                        "Created commit ",
                      )
                    }
                  >
                    Create commit
                  </button>
                </div>
              </>
            ) : (
              <>
                <p className="muted">
                  Choose up to 100 staged files, regardless of your search
                  filter.
                </p>
                {atLimit && (
                  <p role="status">
                    100-file limit reached. Deselect a file to include another.
                  </p>
                )}
                {state.files
                  .filter((f) => f.staged)
                  .map((f) => (
                    <label
                      className="row cursor-pointer whitespace-pre-wrap"
                      key={f.path}
                    >
                      <input
                        type="checkbox"
                        className="checkbox checkbox-sm"
                        checked={paths.includes(f.path)}
                        disabled={atLimit && !paths.includes(f.path)}
                        onChange={(e) => {
                          if (!e.target.checked)
                            choose(paths.filter((p) => p !== f.path));
                          else if (!atLimit) choose([...paths, f.path]);
                        }}
                      />
                      {f.path} · {names[f.staged!]}
                    </label>
                  ))}
                <label className="field">
                  Commit message
                  <textarea
                    className="textarea"
                    value={text}
                    maxLength={8000}
                    onChange={(e) => write(e.target.value)}
                  />
                </label>
                <button
                  className="btn btn-primary"
                  disabled={!text.trim() || !paths.length}
                  onClick={() => apply("commit/preview", commit, "")}
                >
                  Review commit
                </button>
              </>
            )}
          </div>
        )}
        {busy && (
          <div className="p-4">
            <FormResult>Working…</FormResult>
          </div>
        )}
        {error && (
          <div className="p-4">
            <FormResult role="alert">{error}</FormResult>
          </div>
        )}
      </fieldset>
    </Modal>
  );
}
