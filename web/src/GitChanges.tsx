import { useState } from "react";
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

export function GitChanges({ query }: { query: string }) {
  const { data, error } = useFileData<Status>("git");
  const [selected, select] = useState<Change>();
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
        <Modal title={selected.path} close={() => select(undefined)}>
          <Review file={selected} revision={data.revision} />
        </Modal>
      )}
    </>
  );
}

function Review({ file, revision }: { file: Change; revision: string }) {
  const { data, error } = useFileData<{ staged?: string; unstaged?: string }>(
    "git/diff?" + new URLSearchParams({ path: file.path, revision }),
  );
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
            </section>
          ),
      )}
    </div>
  );
}
