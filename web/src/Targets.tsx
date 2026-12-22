import type { Project, Summary } from "./types";

export function targetLabel(
  key: string,
  targets: Project["targets"],
  showId = true,
) {
  const target = targets[key];
  if (!target?.label) return key;
  const kind = { assistant: "Assistant", squad: "Squad", agent: "Agent" };
  return [
    target.account,
    target.label,
    target.kind && kind[target.kind],
    target.mode === "audio" ? "Voice" : "Chat",
    showId && !target.alias && key.slice(-8),
  ]
    .filter(Boolean)
    .join(" · ");
}

// Use the recorded account, even when the current catalog has changed.
export function recordedTarget(
  run: Pick<Summary, "target" | "target_label" | "target_account" | "mode">,
) {
  if (!run.target_label) return run.target;
  if (!run.target_account) return run.target + " · " + run.target_label;
  return [
    run.target_account,
    run.target_label,
    run.mode === "audio" ? "Voice" : "Chat",
    run.target.split(".")[2]?.slice(-8),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function setupSummary(
  project: Project,
  selected: string,
  override: string,
) {
  const { scenarios, rubrics } = project.definition;
  const scenario = scenarios.find((s) => s.id === selected) ?? scenarios[0];
  const key = override || scenario.target;
  const target = project.targets[key];
  const checks =
    typeof scenario.checks === "string"
      ? rubrics[scenario.checks]
      : scenario.checks;
  return [
    scenario.name,
    targetLabel(key, project.targets),
    !target
      ? "Unavailable"
      : scenario.mocks
        ? "Mock responses"
        : target.tools + " tools",
    scenario.persona && project.caller && "Caller " + project.caller.model,
    checks.some((c) => c.kind === "judge") &&
      project.judge &&
      "Judge " +
        [project.judge.model, project.judge.host].filter(Boolean).join(" · "),
    checks.some((c) => c.kind === "evaluator") &&
      project.evaluator &&
      "Evaluator " + project.evaluator.model,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function TargetChoices({
  targets,
  selected,
}: {
  targets: Project["targets"];
  selected: string;
}) {
  const accounts = new Map<string, string[]>();
  const local: string[] = [];
  for (const [key, target] of Object.entries(targets)) {
    if (target.alias && key !== selected) continue;
    if (target.account) {
      if (!accounts.has(target.account)) accounts.set(target.account, []);
      accounts.get(target.account)!.push(key);
    } else {
      local.push(key);
    }
  }
  return (
    <>
      {local.map((key) => (
        <option key={key}>{key}</option>
      ))}
      {[...accounts].map(([account, keys]) => {
        const options = keys.map((key) => ({
          key,
          label: targetLabel(key, targets, false),
        }));
        const counts = new Map<string, number>();
        for (const { label } of options)
          counts.set(label, (counts.get(label) ?? 0) + 1);
        const [provider, profile] = account.split(".", 2);
        return (
          <optgroup
            key={account}
            label={`${provider === "vapi" ? "Vapi" : "Retell"} · ${profile}`}
          >
            {options
              .sort((a, b) => a.label.localeCompare(b.label))
              .map(({ key, label }) => (
                <option value={key} key={key}>
                  {label}
                  {(counts.get(label) ?? 0) > 1 && ` (${key.slice(-8)})`}
                </option>
              ))}
          </optgroup>
        );
      })}
    </>
  );
}
