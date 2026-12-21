import type { Ref } from "react";
import type { Run } from "./types";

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
          These labels apply to this launch and appear in exports. Studio cannot
          verify them. Keep secrets out.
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
