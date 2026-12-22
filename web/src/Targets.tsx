import type { Project } from "./types";

export function targetLabel(key: string, targets: Project["targets"]) {
  const target = targets[key];
  if (!target?.label) return key;
  const kind = { assistant: "Assistant", squad: "Squad", agent: "Agent" };
  return [
    target.label,
    target.kind && kind[target.kind],
    target.mode === "audio" ? "Voice" : "Chat",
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
          label: targetLabel(key, targets),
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
