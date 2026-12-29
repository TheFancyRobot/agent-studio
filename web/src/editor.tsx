import {
  useImperativeHandle,
  type Ref,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Plus, Trash2, X } from "lucide-react";
import { TargetChoices } from "./Targets";
import {
  api,
  ApiError,
  mocksSupported,
  checkKinds,
  type Scenario,
  type Project,
  type Check,
  type CallerProfile,
} from "./types";

export function Seg({
  values,
  current,
  choose,
}: {
  values: string[];
  current: string;
  choose: (v: string) => void;
}) {
  return (
    <div className="seg">
      {values.map((v) => (
        <button
          key={v}
          type="button"
          aria-pressed={current === v}
          onClick={() => choose(v)}
        >
          {v}
        </button>
      ))}
    </div>
  );
}

function focusResult(result: HTMLElement | null) {
  // Disabling the submit button drops focus. Respect a move during the request.
  if (!result || document.activeElement !== document.body) return;
  // Focusing a live region can make Orca announce the result twice.
  result.setAttribute("aria-live", "off");
  result.focus();
  return () => result.removeAttribute("aria-live");
}

export function FormResult({
  children,
  role = "status",
}: {
  children: ReactNode;
  role?: "status" | "alert";
}) {
  return (
    <div role={role} tabIndex={-1} ref={focusResult}>
      {children}
    </div>
  );
}

export function Modal({
  title,
  close,
  children,
  busy = false,
  page = false,
}: {
  page?: boolean;
  busy?: boolean;
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    // Let the browser restore the opener before React removes the dialog.
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={page ? "settings-page" : undefined}
      aria-label={title}
      onCancel={(event) => {
        event.stopPropagation();
        event.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="modal-heading sticky top-0 z-10 bg-base-100 flex justify-between items-center gap-2 border-b border-base-300">
        <h2 className="min-w-0 wrap-anywhere">{title}</h2>
        <button
          className="btn btn-sm btn-ghost"
          disabled={busy}
          aria-label={page ? "Back to workspace" : "Close"}
          onClick={close}
        >
          {page ? (
            <>
              <span className="max-sm:hidden">Back to workspace</span>
              <X className="sm:hidden" />
            </>
          ) : (
            <X />
          )}
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function passRate(threshold: number) {
  return threshold.toLocaleString("en-US", {
    style: "percent",
    maximumSignificantDigits: 17,
  });
}

type Link = { source: string; name: string };

function Library({
  kind,
  names,
  link,
  change,
}: {
  kind: "fixture" | "rubric" | "caller profile";
  names: string[];
  link: Link;
  change: (v: Link) => void;
}) {
  return (
    <div className="space-y-2">
      <label className="field">
        {kind === "fixture"
          ? "Caller fixture"
          : kind === "rubric"
            ? "Evaluation rubric"
            : "Caller profile"}
        <select
          className="select"
          value={link.source}
          onChange={(e) => change({ ...link, source: e.target.value })}
        >
          <option value="">Only this scenario</option>
          {names.map((name) => (
            <option value={name} key={name}>
              {name}
            </option>
          ))}
          <option value="+">Create a shared {kind}…</option>
        </select>
      </label>
      {link.source === "+" ? (
        <label className="field">
          New {kind} ID
          <input
            className="input"
            maxLength={80}
            value={link.name}
            onChange={(e) => change({ ...link, name: e.target.value })}
          />
        </label>
      ) : link.source ? (
        <p className="muted text-sm">
          Linked for future runs. Choose Only this scenario to restore local
          fields.
        </p>
      ) : null}
    </div>
  );
}

function Shared({ link }: { link: Link }) {
  if (!link.source || link.source === "+") return null;
  return (
    <p className="muted">
      Linked to <strong>{link.source}</strong>. Change it under Advanced.
    </p>
  );
}

// Browsers cannot focus a field inside a closed disclosure.
function openDisclosures(field: HTMLElement | null) {
  let parent = field?.closest("details");
  while (parent) {
    parent.open = true;
    parent = parent.parentElement?.closest("details");
  }
}

function reveal(field: HTMLElement | null) {
  openDisclosures(field);
  field?.focus();
}

function describeCheck(c: Check) {
  const subject = [c.tool, c.field].filter(Boolean).join(".");
  const expected =
    c.kind === "tool" ||
    c.kind === "forbidden_tool" ||
    c.kind === "interruption"
      ? ""
      : c.expect;
  return [
    checkKinds[c.kind] ?? c.kind,
    [subject, expected].filter(Boolean).join(" = "),
    c.turn && "Turn " + c.turn,
    c.critical ? "Critical" : c.required === false ? "Optional" : "Required",
  ]
    .filter(Boolean)
    .join(" · ");
}

type Preview = {
  source: string;
  diff: string | null;
  summary?: string[];
  files?: string[];
};

const validId = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$/;
function corrections(
  s: Scenario,
  duplicate: boolean,
  sharedTurns: boolean,
  sharedChecks: boolean,
) {
  const issues: Record<string, string> = {};
  function text(
    id: string,
    label: string,
    value: string,
    prompt = "Enter text.",
  ) {
    if (!value.trim()) issues[id] = label + " · " + prompt;
    else if (Array.from(value.trim()).length > 8000)
      issues[id] = label + " · Use up to 8,000 characters.";
  }
  text("name", "Name", s.name, "Name this scenario.");
  if (!s.id) issues.id = "Scenario ID · Enter a unique ID, such as greeting.";
  else if (!validId.test(s.id))
    issues.id =
      "Scenario ID · Start with a letter or number. Use up to 80 letters, numbers, dots, dashes or underscores.";
  else if (duplicate)
    issues.id = "Scenario ID · Choose an ID that no scenario or suite uses.";
  if (!sharedTurns)
    s.turns.forEach((line, i) =>
      text("turn-" + i, "Turn " + (i + 1), line, "Enter the caller’s message."),
    );
  const names = new Set<string>();
  if (!sharedChecks)
    s.checks.forEach((c, i) => {
      const label = "Check " + (i + 1);
      text("check-" + i, label + " name", c.name);
      const name = c.name.trim();
      if (name && names.has(name))
        issues["check-" + i] = label + " · Choose a unique check name.";
      names.add(name);
      if (
        c.turn != null &&
        (!Number.isInteger(c.turn) || c.turn < 1 || c.turn > 50)
      )
        issues["scope-" + i] =
          label + " · Enter a turn from 1 to 50 or leave it blank.";
      if (c.kind === "latency" && !/^\d{1,9}$/.test(c.expect.trim()))
        issues["expect-" + i] =
          label + " · Enter milliseconds as 1 to 9 digits.";
      else if (
        c.kind !== "tool" &&
        c.kind !== "forbidden_tool" &&
        c.kind !== "interruption"
      )
        text("expect-" + i, label + " expectation", c.expect);
      if (["tool", "forbidden_tool", "argument", "result"].includes(c.kind)) {
        if (!validId.test(c.tool ?? ""))
          issues["tool-" + i] = label + " · Enter a tool ID.";
        if (
          (c.kind === "argument" || c.kind === "result") &&
          !validId.test(c.field ?? "")
        )
          issues["field-" + i] = label + " · Enter a field ID.";
      }
    });
  if (
    !Number.isInteger(s.repeats ?? 1) ||
    (s.repeats ?? 1) < 1 ||
    (s.repeats ?? 1) > 20
  )
    issues.attempts = "Attempts · Enter a whole number from 1 to 20.";
  return issues;
}

function keepFocusVisible(body: HTMLElement | null) {
  if (!body) return;
  const observer = new ResizeObserver(() => {
    const active = document.activeElement;
    if (active?.closest(".editor-body, dialog") === body)
      active.scrollIntoView({ block: "nearest" });
  });
  observer.observe(body);
  return () => observer.disconnect();
}

// A check beyond the script can target a simulated or interactive turn.
function affectedByRemoval(turn: number, length: number) {
  return (c: Check): c is Check & { turn: number } =>
    c.turn !== undefined && c.turn >= turn && c.turn <= length;
}

function RemoveTurn({
  scenario,
  turn,
  shared,
  close,
  apply,
}: {
  scenario: Scenario;
  turn: number;
  shared?: Check[];
  close: () => void;
  apply: (scenario: Scenario, kept: (check: number) => boolean) => void;
}) {
  const { checks, interrupt } = scenario;
  const turns = scenario.turns.filter((_, i) => i + 1 !== turn);
  const affected = affectedByRemoval(turn, scenario.turns.length);
  const linked = shared?.filter(affected);
  const cut = interrupt && interrupt.turn >= turn ? interrupt.turn : undefined;
  const lostCut = cut === turn || cut === 2;
  function destination(label: string, field: string, interruption = false) {
    return (
      <label className="field">
        {label}
        <select
          className="select min-w-0"
          required
          name={field}
          defaultValue=""
        >
          <option value="" disabled>
            Choose what to do
          </option>
          {turns.map(
            (line, i) =>
              (!interruption || i > 0) && (
                <option key={i} value={i + 1}>
                  Turn {i + 1} · {line}
                </option>
              ),
          )}
          {!interruption && <option value="any">Any turn</option>}
          <option value="remove">
            {interruption ? "Remove interruption" : "Delete check"}
          </option>
        </select>
      </label>
    );
  }
  return (
    <Modal title={"Remove turn " + turn + "?"} close={close}>
      <form
        ref={keepFocusVisible}
        onFocus={(event) => {
          if (
            event.target.closest("dialog") ===
            event.currentTarget.closest("dialog")
          )
            event.target.scrollIntoView({ block: "nearest" });
        }}
        className="editor-body space-y-3 p-5 wrap-anywhere"
        id="remove-turn"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          let nextCut = interrupt;
          if (cut && interrupt) {
            const choice = data.get("interrupt");
            nextCut =
              choice === "remove"
                ? undefined
                : {
                    ...interrupt,
                    turn: lostCut ? Number(choice) : cut - 1,
                  };
          }
          apply(
            {
              ...scenario,
              turns,
              interrupt: nextCut,
              checks: checks.flatMap((c, i) => {
                if (!affected(c)) return [c];
                if (c.turn !== turn) return [{ ...c, turn: c.turn - 1 }];
                const value = data.get(String(i));
                return value === "remove"
                  ? []
                  : [
                      {
                        ...c,
                        turn: value === "any" ? undefined : Number(value),
                      },
                    ];
              }),
            },
            (check) => data.get(String(check)) !== "remove",
          );
        }}
      >
        <p>{scenario.turns[turn - 1]}</p>
        {!!linked?.length && (
          <>
            <h3>Shared rubric</h3>
            {linked.map((c) => (
              <p key={c.name}>
                {c.name} · Turn {c.turn} will refer to{" "}
                {c.turn <= turns.length
                  ? "“" + turns[c.turn - 1] + "”"
                  : "a turn beyond the script"}
                .
              </p>
            ))}
            <label className="flex gap-2">
              <input
                type="checkbox"
                required
                className="checkbox checkbox-sm checkbox-primary"
              />
              Keep shared turn numbers. To edit them, cancel and choose Only
              this scenario under Evaluation rubric.
            </label>
          </>
        )}
        {shared && checks.some(affected) && (
          <h3>Local checks if you switch back to Only this scenario</h3>
        )}
        {checks.map(
          (c, i) =>
            affected(c) && (
              <div key={i}>
                {c.turn === turn ? (
                  destination(c.name || "Check " + (i + 1), String(i))
                ) : (
                  <p>
                    {c.name || "Check " + (i + 1)} · Turn {c.turn} →{" "}
                    {c.turn - 1}
                  </p>
                )}
              </div>
            ),
        )}
        {cut &&
          (lostCut ? (
            destination("Interruption on turn " + cut, "interrupt", true)
          ) : (
            <p>
              Interruption · Turn {cut} → {cut - 1}
            </p>
          ))}
      </form>
      <div className="flex flex-wrap justify-end gap-2 p-4 border-t border-base-300">
        <button className="btn" onClick={close}>
          Cancel
        </button>
        <button className="btn btn-primary" form="remove-turn">
          Apply removal
        </button>
      </div>
    </Modal>
  );
}

export function Editor({
  project: initialProject,
  scenario: initialScenario,
  focusAttempts,
  template,
  dirtyDraft,
  close,
  saved,
}: {
  project: Project;
  scenario?: Scenario;
  focusAttempts?: boolean;
  template?: Scenario;
  dirtyDraft: Ref<boolean | "saving">;
  close: () => void;
  saved: (p: Project, id: string) => void;
}) {
  const [project] = useState(initialProject);
  const [scenario] = useState(initialScenario);
  const d = project.definition;
  const original = scenario && d.scenarios.find((v) => v.id === scenario.id);
  const [s, set] = useState<Scenario>(
    scenario
      ? {
          ...scenario,
          persona: original?.persona,
          max_turns: original?.max_turns,
          caller_profile_revision: undefined,
        }
      : (template ?? {
          id: "",
          name: "",
          target: "demo",
          turns: [""],
          checks: [],
        }),
  );
  const [profile, linkProfile] = useState({
    source: original?.caller_profile ?? "",
    name: "",
  });
  const [callerDraft, editCaller] = useState<CallerProfile>({
    behavior: "brevity",
    goal: "",
    max_turns: 6,
  });
  const linkedProfile = d.caller_profiles?.[profile.source];
  const [fixture, linkFixture] = useState({
    source: typeof original?.turns === "string" ? original.turns : "",
    name: "",
  });
  const [rubric, linkRubric] = useState({
    source: typeof original?.checks === "string" ? original.checks : "",
    name: "",
  });
  const linkedTurns =
    fixture.source && fixture.source !== "+"
      ? d.fixtures[fixture.source]
      : undefined;
  const linkedChecks =
    rubric.source && rubric.source !== "+"
      ? d.rubrics[rubric.source]
      : undefined;
  const turns = linkedTurns ?? s.turns;
  const [rate, setRate] = useState<string>();
  const unavailable = !Object.hasOwn(project.targets, s.target);
  const tools = project.targets[s.target]?.mock_tools ?? [];
  const [mockError, setMockError] = useState("");
  const mockInput = useRef<HTMLTextAreaElement>(null);
  function invalidMock(message: string) {
    setMockError(message);
    reveal(mockInput.current);
  }
  const [useMocks, toggleMocks] = useState(!!s.mocks);
  const [responses, editResponses] = useState<string | undefined>(
    s.mocks && JSON.stringify(s.mocks, null, 2),
  );
  const draft =
    responses ??
    JSON.stringify(
      Object.fromEntries(tools.map((tool) => [tool, {}])),
      null,
      2,
    );
  const [suite, chooseSuite] = useState("");
  const [source, write] = useState(project.source);
  const [mode, modeSet] = useState("Form");
  const [error, fail] = useState("");
  const [diagnostic, diagnose] = useState("");
  const [busy, lock] = useState(false);
  const [preview, review] = useState<Preview>();
  useLayoutEffect(() => {
    if (preview) document.getElementById("change-summary")?.focus();
    else if (focusAttempts) reveal(document.getElementById("edit-attempts"));
  }, [preview, focusAttempts]);
  const form = JSON.stringify([
    s,
    suite,
    fixture,
    rubric,
    profile,
    callerDraft,
    rate,
    useMocks,
    responses,
  ]);
  const [originalForm] = useState(form);
  const formDirty = form !== originalForm;
  const yamlDirty = source !== project.source;
  const dirty = formDirty || yamlDirty;
  const inactive =
    mode === "Form" ? yamlDirty && "Project YAML" : formDirty && "Form";
  const [leaving, ask] = useState(false);
  const leave = () => (dirty ? ask(true) : close());
  const [submissions, setSubmissions] = useState(0);
  const validate = submissions > 0;
  const summary = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    if (!busy && submissions) summary.current?.focus();
  }, [error, busy, submissions]);
  const issues =
    mode === "Form"
      ? corrections(
          s,
          !scenario &&
            (d.scenarios.some((v) => v.id === s.id) ||
              Object.hasOwn(d.suites, s.id)),
          !!linkedTurns,
          !!linkedChecks,
        )
      : {};
  function field(key: string) {
    const invalid = validate && Object.hasOwn(issues, key);
    return {
      id: "edit-" + key,
      "aria-invalid": invalid,
      "aria-describedby": invalid ? "issue-" + key : undefined,
    };
  }
  useLayoutEffect(() => {
    if (!dirty) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useImperativeHandle(dirtyDraft, () => (busy && preview ? "saving" : dirty));
  const [removing, remove] = useState<number>();
  const advancedSection = useRef<HTMLDetailsElement>(null);
  const [advanced, setAdvanced] = useState(
    !!(
      s.mocks ||
      s.persona ||
      fixture.source ||
      rubric.source ||
      profile.source ||
      (s.repeats ?? 1) > 1 ||
      (s.threshold ?? 1) < 1
    ),
  );
  // Failure drafts need a review of every check, so they start open.
  const [openChecks, setOpenChecks] = useState(() =>
    s.checks.map(() => !!template),
  );
  function showCheck(i: number, open: boolean) {
    setOpenChecks((previous) => {
      const next = [...previous];
      next[i] = open;
      return next;
    });
  }
  const turnInputs = useRef<(HTMLInputElement | null)[]>([]);
  function applyRemoval(
    turn: number,
    next: Scenario,
    kept: (check: number) => boolean = () => true,
  ) {
    remove(undefined);
    setOpenChecks(
      s.checks.map((_, i) => !!openChecks[i]).filter((_, i) => kept(i)),
    );
    set(next);
    const index = Math.min(turn, next.turns.length) - 1;
    requestAnimationFrame(() => turnInputs.current[index]?.focus());
  }
  function update(i: number, changes: Partial<Check>) {
    set({
      ...s,
      checks: s.checks.map((c, j) => (j === i ? { ...c, ...changes } : c)),
    });
  }
  async function save(previewOnly = false) {
    // Keep the trigger focused during the request so readers don't repeat the dialog.
    if (busy) return;
    fail("");
    diagnose("");
    setSubmissions((n) => n + 1);
    const invalid = Object.keys(issues);
    if (invalid.length) {
      // The browser may still be waiting to report a just-closed disclosure.
      for (const key of invalid)
        openDisclosures(document.getElementById("edit-" + key));
      return;
    }
    if (mode === "Form" && s.interrupt) {
      const delay = s.interrupt.after_ms;
      if (!Number.isInteger(delay) || delay < 0 || delay > 10000) {
        fail(
          "Enter a whole number from 0 to 10,000 ms for the interruption delay.",
        );
        return;
      }
    }
    let mocks: Scenario["mocks"];
    if (mode === "Form" && useMocks && unavailable) {
      mocks = s.mocks;
    } else if (mode === "Form" && useMocks) {
      try {
        mocks = JSON.parse(draft, (_, value) => {
          if (
            typeof value === "number" &&
            Math.abs(value) > Number.MAX_SAFE_INTEGER
          ) {
            throw new RangeError();
          }
          return value;
        });
      } catch (error) {
        invalidMock(
          error instanceof RangeError
            ? "Quote mock numbers outside the safe integer range as strings."
            : "Enter valid JSON for the mock responses.",
        );
        return;
      }
      if (
        !mocks ||
        Array.isArray(mocks) ||
        !mocksSupported(mocks, project.targets[s.target]) ||
        Object.values(mocks).some(
          (v) => v === null || typeof v !== "object" || Array.isArray(v),
        )
      ) {
        invalidMock(
          tools.length
            ? "Enter a response object for each listed tool."
            : "This target does not accept mock responses. Select a compatible target or disable mocks.",
        );
        return;
      }
    }
    let threshold = s.threshold ?? 1;
    if (rate !== undefined) {
      // Shift before parsing so 0.7% round-trips as 0.007.
      const [digits, exponent = "0"] = rate.split(/[eE]/);
      threshold = Number(`${digits}e${Number(exponent) - 2}`);
    }
    if (mode === "Form" && !(threshold > 0 && threshold <= 1)) {
      openDisclosures(advancedSection.current);
      fail("Enter a pass rate above 0% and up to 100%.");
      return;
    }
    const fixtures = { ...d.fixtures };
    const rubrics = { ...d.rubrics };
    const callerProfiles = { ...d.caller_profiles };
    if (mode === "Form") {
      for (const [kind, link, items] of [
        ["fixture", fixture, fixtures],
        ["rubric", rubric, rubrics],
        ["caller profile", profile, callerProfiles],
      ] as const) {
        if (
          link.source === "+" &&
          (!validId.test(link.name) || Object.hasOwn(items, link.name))
        ) {
          openDisclosures(advancedSection.current);
          fail(
            Object.hasOwn(items, link.name)
              ? "Choose a new " + kind + " ID. This one is already in use."
              : "Choose a new " +
                  kind +
                  " ID starting with a letter or number. Use letters, numbers, dots, dashes and underscores.",
          );
          return;
        }
      }
      if (fixture.source === "+") fixtures[fixture.name] = s.turns;
      if (rubric.source === "+") rubrics[rubric.name] = s.checks;
      if (profile.source === "+") callerProfiles[profile.name] = callerDraft;
    }
    const edited = {
      ...s,
      mocks,
      threshold,
      turns: fixture.source === "+" ? fixture.name : fixture.source || s.turns,
      checks: rubric.source === "+" ? rubric.name : rubric.source || s.checks,
      caller_profile:
        (profile.source === "+" ? profile.name : profile.source) || undefined,
      persona: profile.source ? undefined : s.persona,
    };
    lock(true);
    const scenarios = scenario
      ? d.scenarios.map((v) => (v.id === scenario.id ? edited : v))
      : [...d.scenarios, edited];
    try {
      const payload = {
        revision: project.revision,
        ...(preview
          ? { source: preview.source }
          : mode === "Form"
            ? {
                definition: {
                  ...d,
                  fixtures,
                  rubrics,
                  caller_profiles: callerProfiles,
                  scenarios,
                  suites: suite
                    ? { ...d.suites, [suite]: [...d.suites[suite], s.id] }
                    : d.suites,
                },
              }
            : { source }),
      };
      if (
        !preview &&
        (previewOnly ||
          inactive ||
          (mode === "Form" && project.source.includes("#")))
      ) {
        review(await api<Preview>("project/preview", payload));
        return;
      }
      const p = await api<Project>("project", payload, "PUT");
      saved(p, s.id);
    } catch (e) {
      if (e instanceof ApiError && e.reason === "invalid_project") {
        diagnose(e.message);
        fail(
          e.message.includes("at line")
            ? e.message
            : mode === "Project YAML"
              ? "Check the project YAML before saving."
              : !scenario && d.scenarios.length >= 100
                ? "This project already has 100 scenarios. Remove a scenario before adding another."
                : "Check the scenario fields and shared references before saving.",
        );
      } else fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  if (preview) {
    const back = () => {
      review(undefined);
      fail("");
    };
    return (
      <Modal busy={busy} key="preview" title="Preview changes" close={back}>
        <div className="editor-body p-5 space-y-3">
          <section className="space-y-2 wrap-anywhere">
            <h3 id="change-summary" tabIndex={-1}>
              Change summary
            </h3>
            <div id="save-warnings" className="space-y-2 empty:hidden">
              {inactive && (
                <p className="text-warning">
                  Saving {mode} will discard your unsaved {inactive} draft. Go
                  back to keep editing both.
                </p>
              )}
              {preview.files?.length ? (
                <>
                  <p>
                    Saving rewrites these files and removes comments in them.
                  </p>
                  <ul className="list-disc pl-5 font-mono text-sm">
                    {preview.files.map((path) => (
                      <li key={path}>{path}</li>
                    ))}
                  </ul>
                </>
              ) : (
                !project.split &&
                mode === "Form" &&
                preview.diff !== "" && (
                  <p>
                    Saving the form reformats studio.yaml
                    {project.source.includes("#")
                      ? " and removes comments"
                      : ""}
                    .
                  </p>
                )
              )}
            </div>
            {preview.summary?.length ? (
              <ul className="list-disc pl-5">
                {preview.summary.map((line, i) => (
                  <li key={i}>{line}</li>
                ))}
              </ul>
            ) : (
              preview.diff !== "" && (
                <p>
                  No change summary available. Review the file, including
                  formatting and comments.
                </p>
              )
            )}
          </section>
          {preview.diff === "" ? (
            <p>
              {project.split
                ? "No changes to the project files."
                : "No changes to studio.yaml."}
            </p>
          ) : preview.diff === null ? (
            <p>
              This project is large. Expand Proposed source to review the full
              file.
            </p>
          ) : (
            <details>
              <summary>
                {project.split
                  ? "Line changes by file"
                  : "Line changes in studio.yaml"}
              </summary>
              <p>
                <strong>−</strong> Removed · <strong>+</strong> Added
              </p>
              <pre
                className="text-sm"
                role="group"
                aria-label="Proposed changes"
              >
                {preview.diff.split("\n").map((line, i) => {
                  if (
                    i < 2 ||
                    line.startsWith("@@") ||
                    line.startsWith("--- ") ||
                    line.startsWith("+++ ")
                  ) {
                    return (
                      <span className="block muted" key={i}>
                        {line}
                      </span>
                    );
                  }
                  return (
                    <span
                      key={i}
                      className={
                        "flex px-1 " +
                        (line.startsWith("+")
                          ? "bg-success/10"
                          : line.startsWith("-")
                            ? "bg-error/10"
                            : "")
                      }
                    >
                      <span className="w-5 shrink-0 font-bold">{line[0]}</span>
                      <span className="min-w-0 whitespace-break-spaces">
                        {line.slice(1)}
                      </span>
                    </span>
                  );
                })}
              </pre>
            </details>
          )}
          <details>
            <summary>Proposed source</summary>
            <pre className="text-sm" aria-label="Proposed source">
              {preview.source}
            </pre>
          </details>
        </div>
        <div className="p-4 bg-base-100 border-t border-base-300 flex flex-wrap items-center gap-2">
          {error && (
            <span role="alert" className="text-error">
              {error}
            </span>
          )}
          <button className="btn ml-auto" disabled={busy} onClick={back}>
            Back to edit
          </button>
          <button
            className="btn btn-primary"
            aria-describedby="save-warnings"
            disabled={busy || preview.diff === ""}
            onClick={() => save()}
          >
            Save changes
          </button>
        </div>
      </Modal>
    );
  }
  return (
    <Modal
      busy={busy}
      title={scenario ? "Edit scenario" : "New scenario"}
      close={leave}
    >
      {leaving && (
        <Modal title="Discard unsaved changes?" close={() => ask(false)}>
          <div className="p-5 space-y-4">
            <p>
              Closing will discard your{" "}
              {formDirty && yamlDirty
                ? "Form and Project YAML drafts"
                : formDirty
                  ? "Form draft"
                  : "Project YAML draft"}
              .
            </p>
            <div className="flex gap-2 flex-wrap justify-end">
              <button autoFocus className="btn" onClick={() => ask(false)}>
                Keep editing
              </button>
              <button className="btn btn-error" onClick={close}>
                Discard changes
              </button>
            </div>
          </div>
        </Modal>
      )}
      <div
        ref={keepFocusVisible}
        onFocus={(event) => {
          if (
            event.target.closest("dialog") ===
            event.currentTarget.closest("dialog")
          )
            event.target.scrollIntoView({ block: "nearest" });
        }}
        inert={busy}
        className="editor-body p-5 space-y-4"
      >
        {removing && (
          <RemoveTurn
            scenario={s}
            turn={removing}
            shared={linkedChecks}
            close={() => remove(undefined)}
            apply={(next, kept) => applyRemoval(removing, next, kept)}
          />
        )}
        {template ? (
          <p>
            Review each failed check and supply fictional caller turns. Saving
            writes to unencrypted project files. Choose Preview to check the
            changes first.
          </p>
        ) : (
          <Seg
            values={["Form", "Project YAML"]}
            current={mode}
            choose={(value) => {
              modeSet(value);
              fail("");
              setSubmissions(0);
            }}
          />
        )}
        {!template && (
          <p className="muted text-sm" id="editor-scope">
            {project.split
              ? "Project YAML combines separate files. Preview shows which files will change. Edit comments and formatting directly in the checkout."
              : mode === "Form"
                ? "Form edits one scenario. Saving reformats the project and removes comments."
                : "Project YAML edits the whole file."}{" "}
            Each tab has a separate draft. Only {mode} will be saved.
            {inactive && (
              <strong className="block">Unsaved {inactive} draft</strong>
            )}
          </p>
        )}
        {(error || (validate && Object.keys(issues).length > 0)) && (
          <div
            role="group"
            aria-labelledby="edit-feedback"
            className="bg-error/10 p-3 space-y-1 wrap-anywhere rounded-box"
          >
            <h3 id="edit-feedback" tabIndex={-1} ref={summary}>
              {error || "Correct these fields"}
            </h3>
            {error && diagnostic && (
              <details>
                <summary>
                  {mode === "Project YAML"
                    ? "YAML diagnostics"
                    : "Validation details"}
                </summary>
                <pre>{diagnostic}</pre>
              </details>
            )}
            {!error &&
              Object.entries(issues).map(([key, text]) => (
                <button
                  key={key}
                  className="block link text-left"
                  id={"issue-" + key}
                  onClick={() => reveal(document.getElementById("edit-" + key))}
                >
                  {text}
                </button>
              ))}
          </div>
        )}
        {mode === "Form" ? (
          <>
            <div className="flex flex-wrap gap-3">
              <label className="field">
                Name
                <input
                  className="input"
                  {...field("name")}
                  value={s.name}
                  onChange={(e) => set({ ...s, name: e.target.value })}
                />
              </label>
              <label className="field">
                Scenario ID
                <input
                  className="input"
                  disabled={!!scenario}
                  placeholder="first-response"
                  {...field("id")}
                  value={s.id}
                  onChange={(e) => set({ ...s, id: e.target.value })}
                />
              </label>
            </div>
            <label className="field">
              Default target
              <select
                className="select"
                value={s.target}
                onChange={(e) => set({ ...s, target: e.target.value })}
              >
                {unavailable && (
                  <option disabled value={s.target}>
                    Unavailable · {s.target}
                  </option>
                )}
                <TargetChoices targets={project.targets} selected={s.target} />
              </select>
            </label>
            {template && Object.keys(d.suites).length > 0 && (
              <div>
                <label className="field">
                  Add to suite (optional)
                  <select
                    className="select"
                    value={suite}
                    onChange={(e) => chooseSuite(e.target.value)}
                  >
                    <option value="">No suite</option>
                    {Object.keys(d.suites).map((id) => (
                      <option key={id} value={id}>
                        {id}
                      </option>
                    ))}
                  </select>
                </label>
                <p
                  role="status"
                  className="muted mt-1 text-sm wrap-anywhere empty:mt-0"
                >
                  {suite && `Future runs of ${suite} will include this test.`}
                </p>
              </div>
            )}
            <h3>Caller turns</h3>
            <Shared link={fixture} />
            {linkedTurns ? (
              <ol className="list-decimal pl-5 space-y-2 whitespace-pre-wrap wrap-anywhere">
                {linkedTurns.map((text, i) => (
                  <li key={i}>{text}</li>
                ))}
              </ol>
            ) : (
              <>
                {s.turns.map((line, i) => (
                  <div className="flex gap-2 items-center" key={i}>
                    <span className="muted">{i + 1}</span>
                    <input
                      ref={(node) => {
                        turnInputs.current[i] = node;
                      }}
                      aria-label={"Turn " + (i + 1)}
                      className="input w-full"
                      {...field("turn-" + i)}
                      value={line}
                      onChange={(e) =>
                        set({
                          ...s,
                          turns: s.turns.map((v, j) =>
                            i === j ? e.target.value : v,
                          ),
                        })
                      }
                    />
                    <button
                      className="btn btn-ghost btn-sm"
                      disabled={s.turns.length === 1}
                      aria-label={"Remove turn " + (i + 1)}
                      onClick={() => {
                        const affected = affectedByRemoval(
                          i + 1,
                          s.turns.length,
                        );
                        if (
                          s.checks.some(affected) ||
                          linkedChecks?.some(affected) ||
                          (s.interrupt && s.interrupt.turn > i)
                        )
                          remove(i + 1);
                        else
                          applyRemoval(i + 1, {
                            ...s,
                            turns: s.turns.filter((_, j) => j !== i),
                          });
                      }}
                    >
                      <Trash2 />
                    </button>
                  </div>
                ))}
                <button
                  className="linkbtn"
                  onClick={() => set({ ...s, turns: [...s.turns, ""] })}
                >
                  <Plus />
                  Add turn
                </button>
              </>
            )}
            {(turns.length > 1 || s.interrupt) &&
              (project.targets[s.target]?.speech?.tts || s.interrupt) && (
                <section className="cardline p-3 space-y-3">
                  <label className="flex items-center justify-between gap-3 font-medium">
                    Interrupt the agent
                    <input
                      type="checkbox"
                      className="toggle toggle-sm toggle-primary"
                      checked={!!s.interrupt}
                      onChange={(e) =>
                        set({
                          ...s,
                          interrupt: e.target.checked
                            ? { turn: 2, after_ms: 250 }
                            : undefined,
                        })
                      }
                    />
                  </label>
                  {s.interrupt && (
                    <>
                      <div className="flex flex-wrap gap-3">
                        <label className="field">
                          Interrupting turn
                          <select
                            className="select"
                            value={s.interrupt.turn}
                            onChange={(e) =>
                              set({
                                ...s,
                                interrupt: {
                                  ...s.interrupt!,
                                  turn: Number(e.target.value),
                                },
                              })
                            }
                          >
                            {s.interrupt.turn > turns.length && (
                              <option disabled value={s.interrupt.turn}>
                                Choose an available turn
                              </option>
                            )}
                            {turns.slice(1).map((_, i) => (
                              <option key={i} value={i + 2}>
                                Turn {i + 2}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="field">
                          Delay (ms)
                          <input
                            aria-describedby="interruption-help"
                            type="number"
                            min={0}
                            max={10000}
                            className="input"
                            value={
                              Number.isNaN(s.interrupt.after_ms)
                                ? ""
                                : s.interrupt.after_ms
                            }
                            onChange={(e) =>
                              set({
                                ...s,
                                interrupt: {
                                  ...s.interrupt!,
                                  after_ms: e.target.valueAsNumber,
                                },
                              })
                            }
                          />
                        </label>
                      </div>
                      <p id="interruption-help" className="muted">
                        The delay starts when Studio detects speech. If the
                        window closes first, the line becomes a regular turn.
                        Use “Agent says” to check the reply. “Target reports
                        interruption” stays inconclusive without an
                        acknowledgment from the agent.
                      </p>
                    </>
                  )}
                </section>
              )}
            <h3>Evaluation criteria</h3>
            <Shared link={rubric} />
            {(linkedChecks || linkedTurns) &&
              (linkedChecks ?? s.checks).some(
                (c) => c.turn && c.turn > turns.length,
              ) && (
                <p role="status" className="text-sm">
                  A check refers to a turn beyond the script. Review turn
                  numbers unless you expect additional simulated or interactive
                  turns.
                </p>
              )}
            {linkedChecks ? (
              <ul className="space-y-2 wrap-anywhere">
                {linkedChecks.map((c) => (
                  <li key={c.name} className="cardline p-3">
                    <strong className="whitespace-pre-wrap">{c.name}</strong>
                    <p className="muted">
                      {c.critical
                        ? "Critical"
                        : c.required === false
                          ? "Optional"
                          : "Required"}{" "}
                      · {c.turn ? "Turn " + c.turn : "Any turn"} ·{" "}
                      {[checkKinds[c.kind], c.tool, c.field]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                    <p className="whitespace-pre-wrap">{c.expect}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <>
                {s.checks.map((c, i) => (
                  <details
                    key={i}
                    className="cardline"
                    open={!!openChecks[i]}
                    onToggle={(event) => showCheck(i, event.currentTarget.open)}
                  >
                    <summary className="cursor-pointer p-3 wrap-anywhere">
                      <strong>{c.name || "Check " + (i + 1)}</strong>
                      <span className="muted block">{describeCheck(c)}</span>
                    </summary>
                    <div className="p-3 pt-1 space-y-3">
                      <div className="flex items-end gap-2">
                        <label className="field">
                          Check name
                          <input
                            className="input"
                            {...field("check-" + i)}
                            value={c.name}
                            onChange={(e) =>
                              update(i, { name: e.target.value })
                            }
                          />
                        </label>
                        <button
                          aria-label={"Delete check " + (i + 1)}
                          className="btn btn-ghost"
                          onClick={() => {
                            setOpenChecks(openChecks.filter((_, j) => i !== j));
                            set({
                              ...s,
                              checks: s.checks.filter((_, j) => i !== j),
                            });
                          }}
                        >
                          <Trash2 />
                        </button>
                      </div>
                      <div className="flex flex-wrap gap-2 max-sm:flex-col">
                        <label className="field">
                          Rule
                          <select
                            className="select"
                            value={c.kind}
                            onChange={(e) =>
                              update(i, {
                                kind: e.target.value,
                                expect:
                                  e.target.value === "interruption"
                                    ? "reported"
                                    : e.target.value === "forbidden_tool"
                                      ? "absent"
                                      : c.kind === "interruption" ||
                                          c.kind === "forbidden_tool"
                                        ? ""
                                        : c.expect,
                                tool: undefined,
                                field: undefined,
                              })
                            }
                          >
                            {Object.entries(checkKinds).map(([v, t]) => (
                              <option key={v} value={v}>
                                {t}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label className="field">
                          Turn
                          <input
                            type="number"
                            min={1}
                            className="input"
                            placeholder="Any"
                            max={50}
                            {...field("scope-" + i)}
                            value={c.turn ?? ""}
                            onChange={(e) =>
                              update(i, {
                                turn: e.target.value
                                  ? Number(e.target.value)
                                  : undefined,
                              })
                            }
                          />
                        </label>
                      </div>
                      {[
                        "tool",
                        "forbidden_tool",
                        "argument",
                        "result",
                      ].includes(c.kind) && (
                        <div className="flex gap-2">
                          <label className="field">
                            Tool name
                            <input
                              className="input"
                              {...field("tool-" + i)}
                              value={c.tool ?? ""}
                              onChange={(e) =>
                                update(i, {
                                  tool: e.target.value,
                                  ...(c.kind === "tool"
                                    ? { expect: e.target.value }
                                    : {}),
                                })
                              }
                            />
                          </label>
                          {(c.kind === "argument" || c.kind === "result") && (
                            <label className="field">
                              Field
                              <input
                                className="input"
                                {...field("field-" + i)}
                                value={c.field ?? ""}
                                onChange={(e) =>
                                  update(i, { field: e.target.value })
                                }
                              />
                            </label>
                          )}
                        </div>
                      )}
                      {c.kind === "evaluator" && (
                        <p className="muted text-sm wrap-anywhere">
                          {project.evaluator
                            ? "Selected by server · " +
                              project.evaluator.model +
                              " · " +
                              project.evaluator.version
                            : "No evaluator configured. This check will be inconclusive."}
                        </p>
                      )}
                      {c.kind !== "tool" &&
                        c.kind !== "forbidden_tool" &&
                        c.kind !== "interruption" && (
                          <label className="field">
                            {c.kind === "judge" || c.kind === "manual"
                              ? "Grading instructions"
                              : "Expected value"}
                            <input
                              className="input"
                              {...field("expect-" + i)}
                              value={c.expect}
                              onChange={(e) =>
                                update(i, { expect: e.target.value })
                              }
                            />
                          </label>
                        )}
                      <label className="mr-4">
                        <input
                          type="checkbox"
                          className="checkbox checkbox-xs"
                          checked={c.required !== false}
                          onChange={(e) =>
                            update(i, {
                              required: e.target.checked,
                              critical: false,
                            })
                          }
                        />{" "}
                        Required
                      </label>
                      <label>
                        <input
                          className="checkbox checkbox-xs"
                          type="checkbox"
                          checked={!!c.critical}
                          onChange={(e) =>
                            update(i, {
                              critical: e.target.checked,
                              required: true,
                            })
                          }
                        />{" "}
                        Critical
                      </label>
                    </div>
                  </details>
                ))}
                <button
                  className="linkbtn"
                  onClick={() => {
                    showCheck(s.checks.length, true);
                    set({
                      ...s,
                      checks: [
                        ...s.checks,
                        { name: "", kind: "contains", expect: "" },
                      ],
                    });
                  }}
                >
                  <Plus />
                  Add check
                </button>
              </>
            )}
            <details
              className="cardline"
              ref={advancedSection}
              open={advanced}
              onToggle={(event) => setAdvanced(event.currentTarget.open)}
            >
              <summary className="cursor-pointer p-3 font-semibold">
                Advanced
                <span className="muted block font-normal">
                  Attempts, simulated caller, shared definitions and mocks
                </span>
              </summary>
              <div className="p-3 pt-1 space-y-4">
                <div className="flex flex-wrap items-end gap-3">
                  <label className="field">
                    Attempts
                    <input
                      className="input"
                      type="number"
                      min="1"
                      max="20"
                      {...field("attempts")}
                      value={s.repeats ?? 1}
                      onChange={(e) => set({ ...s, repeats: +e.target.value })}
                    />
                  </label>
                  <label className="field">
                    Required pass rate (%)
                    <input
                      className="input"
                      type="number"
                      min={Number.MIN_VALUE}
                      max="100"
                      step="any"
                      value={rate ?? passRate(s.threshold ?? 1).slice(0, -1)}
                      onChange={(e) => setRate(e.target.value)}
                    />
                  </label>
                </div>
                <Library
                  kind="caller profile"
                  names={Object.keys(d.caller_profiles ?? {})}
                  link={profile}
                  change={(value) => {
                    fail("");
                    linkProfile(value);
                  }}
                />
                {linkedProfile && (
                  <p className="muted">
                    {linkedProfile.goal} · {linkedProfile.behavior} · up to{" "}
                    {linkedProfile.max_turns} caller turns
                  </p>
                )}
                {profile.source === "+" && (
                  <div className="space-y-2">
                    <label className="field">
                      Caller behavior
                      <select
                        className="select"
                        value={callerDraft.behavior}
                        onChange={(event) =>
                          editCaller({
                            ...callerDraft,
                            behavior: event.target
                              .value as CallerProfile["behavior"],
                          })
                        }
                      >
                        <option value="brevity">Brevity</option>
                        <option value="correction">Correction</option>
                        <option value="handoff">Handoff</option>
                      </select>
                    </label>
                    <label className="field">
                      Caller goal
                      <textarea
                        className="textarea"
                        maxLength={7800}
                        required
                        value={callerDraft.goal}
                        onChange={(event) =>
                          editCaller({
                            ...callerDraft,
                            goal: event.target.value,
                          })
                        }
                      />
                    </label>
                    <label className="field">
                      Caller turn limit
                      <input
                        className="input"
                        type="number"
                        required
                        min={1}
                        max={50}
                        value={callerDraft.max_turns}
                        onChange={(event) =>
                          editCaller({
                            ...callerDraft,
                            max_turns: Number(event.target.value),
                          })
                        }
                      />
                    </label>
                  </div>
                )}
                {!profile.source && (
                  <label className="field">
                    Simulated caller instructions (optional)
                    <textarea
                      className="textarea"
                      placeholder="Continue after scripted turns using the caller model"
                      value={s.persona ?? ""}
                      onChange={(e) =>
                        set({ ...s, persona: e.target.value || undefined })
                      }
                    />
                  </label>
                )}
                <Library
                  kind="fixture"
                  names={Object.keys(d.fixtures)}
                  link={fixture}
                  change={(value) => {
                    fail("");
                    linkFixture(value);
                  }}
                />
                <Library
                  kind="rubric"
                  names={Object.keys(d.rubrics)}
                  link={rubric}
                  change={(value) => {
                    fail("");
                    linkRubric(value);
                  }}
                />
                {(tools.length > 0 || useMocks) && (
                  <fieldset className="space-y-2">
                    <label className="flex gap-2 items-center font-medium">
                      <input
                        type="checkbox"
                        checked={useMocks}
                        className="checkbox checkbox-sm checkbox-primary"
                        onChange={(e) => {
                          toggleMocks(e.target.checked);
                          setMockError("");
                        }}
                      />
                      Mock tool responses
                    </label>
                    {useMocks && (
                      <>
                        <p className="muted wrap-anywhere">
                          {unavailable
                            ? "Saved responses are read-only until you select an available target."
                            : tools.length
                              ? "Enter a fixed result for each tool. Include " +
                                tools.join(", ") +
                                ". Use fictional data only."
                              : "This target does not support mocks. Your responses are preserved while editing."}
                        </p>
                        <label className="field">
                          Responses (JSON)
                          <textarea
                            className="textarea w-full font-mono min-h-44"
                            ref={mockInput}
                            readOnly={unavailable}
                            aria-invalid={!!mockError}
                            aria-describedby={
                              mockError ? "mock-error" : undefined
                            }
                            spellCheck={false}
                            value={draft}
                            onChange={(e) => {
                              editResponses(e.target.value);
                              setMockError("");
                            }}
                          />
                        </label>
                        {mockError && (
                          <p
                            id="mock-error"
                            role="alert"
                            className="text-error"
                          >
                            {mockError}
                          </p>
                        )}
                      </>
                    )}
                  </fieldset>
                )}
              </div>
            </details>
          </>
        ) : (
          <label className="field">
            Project source
            <textarea
              className="textarea font-mono w-full h-[55vh]"
              aria-describedby="editor-scope"
              spellCheck={false}
              value={source}
              onChange={(e) => write(e.target.value)}
            />
          </label>
        )}
      </div>
      <div className="p-4 bg-base-100 border-t border-base-300 flex flex-wrap items-center gap-2">
        {!template && !project.split && (
          <button
            className="linkbtn aria-disabled:cursor-not-allowed"
            aria-disabled={busy}
            onClick={() => save(true)}
          >
            Preview
          </button>
        )}
        <button disabled={busy} className="btn ml-auto" onClick={leave}>
          Cancel
        </button>
        <button
          aria-disabled={busy}
          className="btn btn-primary"
          onClick={() => save(!!template || !!project.split)}
        >
          {template || project.split ? "Preview" : "Save changes"}
        </button>
      </div>
    </Modal>
  );
}
