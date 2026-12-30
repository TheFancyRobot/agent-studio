import { useState, type Ref } from "react";
import { api } from "./types";
import { FileDiff, FormResult, Modal } from "./editor";
import { useFileData } from "./useFileData";
import { useWorkspaceDraft, type WorkspaceDraft } from "./useWorkspaceDraft";

type Target = {
  provider: string;
  type: string;
  environment: string;
  account: string;
  org: string;
  mode: "read" | "direct" | "ci";
  branch?: string;
  destination: string;
  pending?: { target: string; commit: string };
};
type Item = {
  resource: string;
  path?: string;
  remote_id?: string;
  operation: string;
  dependencies?: string[];
  diff?: string;
  drift?: boolean;
};
type Plan = {
  branch: string;
  commit: string;
  items: Item[];
  warnings: string[];
  files: { path: string; diff: string }[];
  preview_revision: string | null;
};
const operations = {
  compare: ["Compare with provider", ""],
  pull: ["Pull from provider", "Save pulled files"],
  deploy: ["Deploy committed resources", "Deploy to provider"],
  promote: ["Promote Vapi files", "Save promotion"],
  reconcile: ["Reconcile previous delivery", "Record results"],
  handoff: ["Push for CI", "Push reviewed commit"],
};
type Action = keyof typeof operations;
const kinds = [
  "assistants",
  "tools",
  "squads",
  "structuredOutputs",
  "evals",
  "simulationPersonalities",
  "simulationScenarios",
  "simulations",
  "simulationSuites",
];

export function Delivery({
  draftRef,
  close,
  done,
}: {
  draftRef: Ref<WorkspaceDraft>;
  close: () => void;
  done: (message: string) => void;
}) {
  const { data, error } = useFileData<Record<string, Target>>("delivery");
  const [target, choose] = useState("");
  const [action, select] = useState<Action>();
  const [kind, resource] = useState("");
  const [source, from] = useState("");
  const [pipeline, via] = useState("");
  const [plan, review] = useState<Plan>();
  const [busy, wait] = useState(false);
  const [problem, fail] = useState("");
  const [confirmed, confirm] = useState(false);
  const canLeave = useWorkspaceDraft(
    draftRef,
    busy,
    busy,
    "A delivery request is in progress.",
  );
  const current = data?.[target];
  const sources = Object.keys(data ?? {}).filter(
    (name) =>
      data?.[name].provider === current?.provider &&
      data?.[name].account !== current?.account,
  );
  const actions: Action[] = current?.pending
    ? ["reconcile"]
    : current?.mode === "ci"
      ? ["handoff"]
      : ["compare", "pull"];
  if (!current?.pending) {
    if (current?.mode === "direct") actions.push("deploy");
    if (current?.type === "vapi" && sources.length) actions.push("promote");
  }
  const choice = action ?? actions[0];
  const body = {
    target,
    action: choice,
    ...(choice === "promote" ? { source, pipeline } : {}),
    ...(choice === "pull" && kind ? { kind } : {}),
  };
  async function submit() {
    wait(true);
    fail("");
    try {
      if (plan?.preview_revision) {
        const result = await api<{ message: string }>("delivery/apply", {
          ...body,
          preview_revision: plan.preview_revision,
        });
        done(result.message);
      } else {
        review(await api<Plan>("delivery/preview", body));
      }
    } catch (e) {
      review(undefined);
      fail((e as Error).message);
    } finally {
      wait(false);
      confirm(false);
    }
  }
  return (
    <Modal
      title="Provider delivery"
      busy={busy}
      close={() => {
        if (canLeave()) close();
      }}
    >
      <fieldset disabled={busy} className="p-4 min-w-0 space-y-4 wrap-anywhere">
        {error ? (
          <FormResult role="alert">{error}</FormResult>
        ) : !data ? (
          <FormResult>Checking operator policy…</FormResult>
        ) : !Object.keys(data).length ? (
          <p>
            Delivery is off. Open with <code>--delivery-policy FILE</code> to
            connect a trusted destination.{" "}
            <a
              className="link"
              href="https://thefancyrobot.github.io/agent-studio/guides/provider-delivery/"
            >
              Set up delivery
            </a>
          </p>
        ) : (
          <>
            {!plan && (
              <label className="field">
                Destination
                <select
                  className="select w-full"
                  value={target}
                  onChange={(e) => {
                    choose(e.target.value);
                    select(undefined);
                    from("");
                    via("");
                    resource("");
                    fail("");
                  }}
                >
                  <option value="">Choose an environment</option>
                  {Object.entries(data).map(([name, t]) => (
                    <option key={name} value={name}>
                      {name} · {t.provider} / {t.environment} · {t.mode}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {current && (
              <>
                <section className="space-y-1">
                  <h3>
                    {current.type} · {current.provider} / {current.environment}
                  </h3>
                  <p>
                    {current.org} · Account <code>{current.account}</code>
                  </p>
                  <p className="muted">
                    {current.mode === "ci"
                      ? "CI only"
                      : current.mode === "direct"
                        ? "Direct deployment enabled"
                        : "Read only"}{" "}
                    · {current.destination}
                  </p>
                  {current.pending ? (
                    <p className="text-warning">
                      Reconcile {current.pending.target} at{" "}
                      <code>{current.pending.commit}</code> before another
                      delivery.
                    </p>
                  ) : (
                    current.branch &&
                    !plan && (
                      <p>
                        Required branch <code>{current.branch}</code>
                      </p>
                    )
                  )}
                </section>
                {current.pending && current.pending.target !== target ? (
                  <p>Choose the destination with the pending request.</p>
                ) : !plan ? (
                  <>
                    <label className="field">
                      Action
                      <select
                        className="select w-full"
                        value={choice}
                        onChange={(e) => {
                          select(e.target.value as Action);
                          fail("");
                        }}
                      >
                        {actions.map((a) => (
                          <option key={a} value={a}>
                            {operations[a][0]}
                          </option>
                        ))}
                      </select>
                    </label>
                    {choice === "pull" && (
                      <label className="field">
                        Resource type
                        <select
                          className="select w-full"
                          value={kind}
                          onChange={(e) => resource(e.target.value)}
                        >
                          <option value="">All supported types</option>
                          {kinds.map((k) => (
                            <option key={k} value={k}>
                              {k}
                            </option>
                          ))}
                        </select>
                      </label>
                    )}
                    {choice === "promote" && (
                      <>
                        <label className="field">
                          Source environment
                          <select
                            className="select w-full"
                            value={source}
                            onChange={(e) => from(e.target.value)}
                          >
                            <option value="">Choose a source</option>
                            {sources.map((s) => (
                              <option key={s} value={s}>
                                {s} · {data[s].org}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="field">
                          Pipeline in promotion.yml
                          <input
                            className="input w-full"
                            value={pipeline}
                            onChange={(e) => via(e.target.value)}
                          />
                        </label>
                      </>
                    )}
                    <p className="muted">
                      Start from a clean commit. Preview leaves provider
                      resources and working files unchanged.
                    </p>
                    <button
                      className="btn btn-primary"
                      disabled={choice === "promote" && (!source || !pipeline)}
                      onClick={submit}
                    >
                      Preview changes
                    </button>
                  </>
                ) : (
                  <>
                    <h3 role="status">
                      {operations[choice][0]} · {plan.items.length} resources
                    </h3>
                    <p>
                      Branch <code>{plan.branch}</code> · Commit{" "}
                      <code>{plan.commit}</code>
                    </p>
                    {choice === "promote" && (
                      <p>
                        From {source} via {pipeline}
                      </p>
                    )}
                    {plan.warnings.map((warning, i) => (
                      <p key={i} className="text-warning">
                        {warning}
                      </p>
                    ))}
                    <div className="divide-y divide-base-300">
                      {plan.items.map((item) => (
                        <details
                          key={item.resource}
                          open={item.operation !== "unchanged"}
                          className="py-2"
                        >
                          <summary className="cursor-pointer font-semibold">
                            {item.operation} · {item.resource}
                            {item.drift && " · Remote drift"}
                          </summary>
                          {item.path && <p>{item.path}</p>}
                          {item.remote_id && (
                            <p>
                              Remote ID <code>{item.remote_id}</code>
                            </p>
                          )}
                          {!!item.dependencies?.length && (
                            <p>Depends on {item.dependencies.join(", ")}</p>
                          )}
                          {item.diff && <FileDiff diff={item.diff} />}
                        </details>
                      ))}
                      {plan.files.map((file) => (
                        <details open key={file.path} className="py-2">
                          <summary className="cursor-pointer font-semibold">
                            {file.path}
                          </summary>
                          <FileDiff diff={file.diff} />
                        </details>
                      ))}
                    </div>
                    {plan.preview_revision ? (
                      <label className="row cursor-pointer">
                        <input
                          type="checkbox"
                          className="checkbox checkbox-sm"
                          checked={confirmed}
                          onChange={(e) => confirm(e.target.checked)}
                        />
                        I reviewed these changes for {target} ({current.account}
                        ).
                      </label>
                    ) : (
                      choice !== "compare" && <p>No changes to apply.</p>
                    )}
                    <div className="flex flex-wrap gap-2 justify-end">
                      <button
                        className="btn"
                        onClick={() => {
                          review(undefined);
                          confirm(false);
                        }}
                      >
                        Back to delivery
                      </button>
                      {plan.preview_revision && (
                        <button
                          className="btn btn-primary"
                          disabled={!confirmed}
                          onClick={submit}
                        >
                          {operations[choice][1]}
                        </button>
                      )}
                    </div>
                  </>
                )}
              </>
            )}
          </>
        )}
        {busy && (
          <FormResult>
            {plan
              ? "Checking the latest state and applying…"
              : "Preparing review…"}
          </FormResult>
        )}
        {problem && <FormResult role="alert">{problem}</FormResult>}
      </fieldset>
    </Modal>
  );
}
