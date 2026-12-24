import { useLayoutEffect, useRef, useState } from "react";
import type { Comparison, Item, Run } from "./types";

export function evidenceHash(
  id: string,
  grade: number,
  attempt: number,
  event?: number,
) {
  return (
    "#" +
    id +
    "?grade=" +
    grade +
    "&attempt=" +
    attempt +
    (event ? "&event=" + event : "")
  );
}

export function readEvidence() {
  const [id, query] = location.hash.slice(1).split("?");
  if (!query) return { id };
  const params = new URLSearchParams(query);
  const grade = Number(params.get("grade"));
  const attempt = Number(params.get("attempt"));
  const event = params.has("event") ? Number(params.get("event")) : undefined;
  const invalid = [grade, attempt, event ?? 1].some(
    (n) => !Number.isSafeInteger(n) || n < 1,
  );
  return { id, grade, attempt, event, invalid };
}

export function Copy({ value, label }: { value: string; label: string }) {
  const [result, report] = useState<"copied" | "manual">();
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      report("copied");
    } catch {
      report("manual");
    }
  }
  return (
    <div className="flex flex-wrap gap-2 items-center min-w-0">
      <button className="linkbtn" onClick={copy}>
        {label}
      </button>
      {result === "copied" && (
        <span className="muted" role="status">
          Copied
        </span>
      )}
      {result === "manual" && (
        <label className="field min-w-0 basis-full! grid-cols-1">
          Copy manually
          <input
            className="input input-sm min-w-0"
            readOnly
            autoFocus
            onFocus={(e) => e.target.select()}
            value={value}
          />
        </label>
      )}
    </div>
  );
}

function comparable(value: unknown) {
  return JSON.stringify(value, (_, v) =>
    v && typeof v === "object" && !Array.isArray(v)
      ? Object.fromEntries(
          Object.keys(v)
            .sort()
            .map((k) => [k, v[k]]),
        )
      : v,
  );
}

function callKey(e: Item) {
  return JSON.stringify([e.turn, e.name]);
}

// A citation may omit other calls of the same tool. Check the entire turn.
function uniqueCalls(events: Item[] = []) {
  const calls = new Map<string, Item | null>();
  for (const e of events) {
    if (e.kind !== "tool" || !e.name) continue;
    const key = callKey(e);
    calls.set(key, calls.has(key) ? null : e);
  }
  return calls;
}

function Arguments({ before, after }: { before: Item; after: Item }) {
  const [visible, set] = useState(false);
  const a = before.data ?? {},
    b = after.data ?? {};
  const fields = Object.keys({ ...a, ...b }).filter(
    (key) => comparable(a[key]) !== comparable(b[key]),
  );
  if (!fields.length) return null;
  return (
    <div>
      <button
        className="linkbtn"
        aria-expanded={visible}
        onClick={() => set(!visible)}
      >
        {visible ? "Hide" : "Show"} changed arguments · {before.name}
      </button>
      {visible &&
        fields.map((key) => (
          <p key={key}>
            <strong>{key}</strong> ·{" "}
            <code>{JSON.stringify(a[key]) ?? "Absent"}</code> →{" "}
            <code>{JSON.stringify(b[key]) ?? "Absent"}</code>
          </p>
        ))}
    </div>
  );
}

export function Baseline({
  onCurrent,
  diff,
  previous,
  run,
  attempt,
}: {
  onCurrent: (event: number, check: string) => void;
  diff: Comparison;
  previous: Run;
  run: Run;
  attempt: number;
}) {
  const oldCalls = uniqueCalls(previous.attempts[attempt]?.events);
  const newCalls = uniqueCalls(run.attempts[attempt]?.events);
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "center" });
  }, [diff]);
  function events(source: Run, version: number, name: string) {
    const check = source.grades[version - 1]?.attempts[attempt]?.checks.find(
      (c) => c.name === name,
    );
    return (
      source.attempts[attempt]?.events.filter((e) =>
        check?.evidence.includes(e.id),
      ) ?? []
    );
  }
  return (
    <section
      aria-label="Baseline comparison"
      className="cardline p-3 space-y-2 wrap-anywhere"
    >
      <h3 ref={heading} tabIndex={-1}>
        Baseline comparison
      </h3>
      <p>
        {diff.target} · {diff.baseline.slice(0, 8)} · v{diff.baseline_version} →
        Current v{diff.version}
      </p>
      <p>
        {diff.before} → {run.grades[diff.version - 1].verdict}
      </p>
      {diff.same_tools === false && (
        <p className="text-warning">Tool policies or mock responses differ</p>
      )}
      {diff.same_speech === false && (
        <p className="text-warning">Speech profiles differ</p>
      )}
      {!diff.same_policy && (
        <p className="text-warning">Grading policies differ</p>
      )}
      {!diff.same_definition && (
        <p className="text-warning">Definitions differ</p>
      )}
      {diff.checks
        .filter((c) => c.attempt === attempt + 1)
        .map((c) => {
          const before = events(previous, diff.baseline_version, c.name);
          const after = events(run, diff.version, c.name);
          return (
            <div
              key={attempt + ":" + c.name}
              className="border-t border-base-300 pt-2 text-sm space-y-1"
            >
              <p>
                {c.name} · {c.before ?? "—"} → {c.after ?? "—"}
              </p>
              {(
                [
                  ["Baseline", previous.id, diff.baseline_version, before],
                  ["Current", run.id, diff.version, after],
                ] as const
              ).map(([side, id, version, items]) => (
                <div key={side} className="flex flex-wrap gap-x-3">
                  {items.length ? (
                    items.map((e) => (
                      <a
                        key={e.id}
                        className="linkbtn"
                        href={evidenceHash(id, version, attempt + 1, e.id)}
                        onClick={(event) => {
                          if (
                            side === "Current" &&
                            !event.ctrlKey &&
                            !event.metaKey &&
                            !event.shiftKey &&
                            !event.altKey
                          ) {
                            event.preventDefault();
                            onCurrent(e.id, c.name);
                          }
                        }}
                      >
                        {side} event #{e.id}
                      </a>
                    ))
                  ) : (
                    <span className="muted">{side} · No citation</span>
                  )}
                </div>
              ))}
              {before
                .filter((e) => e.kind === "tool")
                .map((e) => {
                  const key = callKey(e);
                  const next = newCalls.get(key);
                  return (
                    oldCalls.get(key) === e &&
                    next &&
                    after.includes(next) && (
                      <Arguments key={e.id} before={e} after={next} />
                    )
                  );
                })}
            </div>
          );
        })}
    </section>
  );
}
