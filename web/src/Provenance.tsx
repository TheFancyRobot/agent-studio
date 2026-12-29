import type { Ref } from "react";
import type { DeploymentCheck, Run } from "./types";

export function VersionFields({ ref }: { ref: Ref<HTMLFormElement> }) {
  return (
    <details className="mt-3">
      <summary className="cursor-pointer">Agent version (optional)</summary>
      <form
        ref={ref}
        className="mt-2 grid gap-2"
        autoComplete="off"
        onSubmit={(e) => e.preventDefault()}
      >
        <p className="muted">
          Labels appear in exports. Keep secrets out. To compare a voice call
          with an expected version, use a label like retell-v2,
          vapi-assistant-v2 or vapi-squad-v2. Studio cannot verify the source
          code.
        </p>
        <label className="field">
          Git commit
          <input
            className="input w-full"
            name="commit"
            pattern="[a-fA-F0-9]{40}([a-fA-F0-9]{24})?"
            title="Use the full 40 or 64 hexadecimal characters"
            placeholder="Full 40 or 64 character ID"
          />
        </label>
        <label className="field">
          Local edits
          <select className="select w-full" name="edits">
            <option value="">Unknown</option>
            <option value="clean">Clean</option>
            <option value="modified">Modified</option>
          </select>
        </label>
        <label className="field">
          Deployment label
          <input
            className="input w-full"
            name="deployment"
            pattern="[a-zA-Z0-9][a-zA-Z0-9_.\-]{0,79}"
            title="Start with a letter or digit. Use up to 80 letters, digits, dots, underscores or hyphens."
            placeholder="staging-42"
          />
        </label>
      </form>
    </details>
  );
}

export function AgentVersion({
  value,
  short = false,
}: {
  value: Run["provenance"];
  short?: boolean;
}) {
  if (!value) return null;
  return (
    <div className="wrap-anywhere">
      <strong>Reported version</strong>
      {value.commit && (
        <div>Git {short ? value.commit.slice(0, 8) : value.commit}</div>
      )}
      {value.edits && <div>Local edits · {value.edits}</div>}
      {value.deployment && <div>Deployment · {value.deployment}</div>}
    </div>
  );
}

export function ObservedDeployment({
  check,
  attempt,
}: {
  check: DeploymentCheck | null;
  attempt?: number;
}) {
  return (
    <div className="wrap-anywhere">
      {attempt && `Attempt ${attempt} · `}
      Provider version · {check?.observed ?? "Unavailable"}
      {check?.matches != null && (
        <div className={check.matches ? "muted" : "font-semibold"}>
          {check.matches
            ? "Matches reported deployment"
            : "Differs from reported deployment"}
        </div>
      )}
    </div>
  );
}
