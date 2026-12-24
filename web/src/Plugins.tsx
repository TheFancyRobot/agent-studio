import { useState } from "react";
import { api } from "./types";

type Declaration = {
  status: string;
  distribution?: string;
  manifest?: {
    id: string;
    version: string;
    sdk_min: number;
    sdk_max: number;
    capabilities: string[];
    settings: Record<string, string>;
    dependencies: string[];
    access: string[];
  };
};

export function Plugins() {
  const [rows, setRows] = useState<Declaration[]>();
  const [error, fail] = useState("");
  const [busy, load] = useState(false);
  async function check() {
    load(true);
    fail("");
    try {
      setRows(await api<Declaration[]>("plugins"));
    } catch (e) {
      setRows(undefined);
      fail((e as Error).message);
    } finally {
      load(false);
    }
  }
  return (
    <section
      aria-label="Backend plugins"
      className="border-t border-base-300 space-y-2 pt-4"
    >
      <h3>Backend plugins</h3>
      <p className="muted">
        Check installed manifests without loading plugin code. Only the server
        operator can enable plugins.
      </p>
      <button className="btn btn-sm" disabled={busy} onClick={check}>
        {busy ? "Checking…" : "Check manifests"}
      </button>
      {error && <p role="alert">{error}</p>}
      {rows && (
        <>
          <p role="status">
            {rows.length
              ? "Manifests found · " + rows.length
              : "No manifests found. Older plugins may have none."}
          </p>
          {rows.length > 0 && (
            <p className="muted">
              Compatible checks metadata only. It does not confirm activation or
              runtime behavior. Requested access is self-reported. Enabled
              plugins run with the server’s permissions.
            </p>
          )}
          {rows.some((row) => !row.manifest) && (
            <p className="wrap-anywhere">
              In the server environment, check each reviewed plugin ID offline
              with <code>python -m agent_studio.plugins &lt;id&gt;</code>. Use
              the ID from the{" "}
              <a
                className="link"
                href="https://thefancyrobot.github.io/agent-studio/reference/plugins/#start-a-plugin-from-the-example"
                rel="noreferrer"
                target="_blank"
              >
                plugin registration
              </a>
              .
            </p>
          )}
          {rows.map(({ manifest: m, status, distribution }, i) =>
            m ? (
              <details key={i} className="cardline wrap-anywhere p-3">
                <summary className="cursor-pointer">
                  {m.id} · {m.version} · {status}
                </summary>
                <p>
                  SDK {m.sdk_min}–{m.sdk_max} · {m.capabilities.join(", ")}
                </p>
                <p>
                  Requested access · {m.access.join(", ") || "None declared"}
                </p>
                <p>
                  Dependencies · {m.dependencies.join(", ") || "None declared"}
                </p>
                <p>
                  Settings ·{" "}
                  {Object.entries(m.settings)
                    .map(([key, type]) => key + " (" + type + ")")
                    .join(", ") || "None"}
                </p>
              </details>
            ) : (
              <p key={i} className="wrap-anywhere">
                Invalid manifest · {distribution ?? "Package unverified"}
              </p>
            ),
          )}
        </>
      )}
    </section>
  );
}
