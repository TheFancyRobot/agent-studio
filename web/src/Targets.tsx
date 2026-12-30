import {
  accountProviders,
  type Project,
  type SpeechProfile,
  type SpeechRole,
  type Summary,
} from "./types";

export function targetLabel(
  key: string,
  targets: Project["targets"],
  showId = true,
) {
  const target = targets[key];
  if (!target?.label) return key;
  const kind = {
    assistant: "Assistant",
    squad: "Squad",
    agent: "Agent",
    model: "Model",
  };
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
  const [prefix, , id] = run.target.split(".");
  const kind: Record<string, string> = {
    vapi: "Assistant",
    "vapi-squad": "Squad",
    retell: "Agent",
    elevenlabs: "Agent",
    "openai-realtime": "Model",
  };
  return [
    run.target_account,
    run.target_label,
    kind[prefix.replace(/-voice$/, "")],
    run.mode === "audio" ? "Voice" : "Chat",
    id?.slice(-8),
  ]
    .filter(Boolean)
    .join(" · ");
}

export function describeProfile(p: SpeechProfile) {
  return [p.name, p.voice, p.model, p.provider].filter(Boolean).join(" · ");
}

export function setupSummary(
  project: Project,
  selected: string,
  override: string,
  speech: Partial<Record<SpeechRole, string>>,
  manual: boolean,
) {
  const { scenarios, rubrics } = project.definition;
  const scenario = scenarios.find((s) => s.id === selected) ?? scenarios[0];
  if (!scenario) return "No scenario selected";
  const key = override || scenario.target;
  const target = project.targets[key];
  const checks =
    typeof scenario.checks === "string"
      ? rubrics[scenario.checks]
      : scenario.checks;
  function recipient(role: "target" | "caller" | "judge") {
    if (!project.managed_roles.includes(role) && project.integrations[role]) {
      const { provider, model } = project.integrations[role];
      return [model, provider].join(" · ");
    }
    if (role === "target") return target.version;
    const model = project[role];
    return model
      ? [model.model, model.host, model.plugin, model.version]
          .filter(Boolean)
          .join(" · ")
      : "Unavailable";
  }
  function profile(role: SpeechRole, label: string) {
    const options = target?.speech?.[role];
    if (!options?.length) return;
    const choice = speech[role];
    const active = choice ? options.find((p) => p.name === choice) : options[0];
    return label + (active ? describeProfile(active) : choice + " unavailable");
  }
  return [
    scenario.name,
    targetLabel(key, project.targets),
    key === "chat" && target && recipient("target"),
    !target
      ? "Unavailable"
      : scenario.mocks
        ? "Mock responses"
        : target.tools + " tools",
    profile("tts", "Caller voice "),
    profile("stt", "Reply transcription "),
    !manual &&
      (scenario.persona || scenario.caller_profile) &&
      "Caller " + recipient("caller"),
    scenario.acoustics &&
      "Caller audio " +
        scenario.acoustics.fixture +
        " · " +
        (scenario.acoustics.version ?? "pcm-v1") +
        (scenario.acoustics.fixture === "noise"
          ? " · seed " + (scenario.acoustics.seed ?? 0)
          : ""),
    scenario.decision_prefix &&
      "Decision prefix · " + scenario.decision_prefix.length + " messages",
    checks.some((c) => c.kind === "judge") && "Judge " + recipient("judge"),
    checks.some((c) => c.kind === "evaluator") &&
      project.evaluator &&
      "Evaluator " +
        project.evaluator.model +
        " · " +
        project.evaluator.version,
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
            label={`${accountProviders[provider] ?? provider} · ${profile}`}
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
