import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Fingerprint, AudioLines } from "lucide-react";
import "./style.css";

type Session = { org: string; label: string; scopes: [string, string][] };
async function post(path: string, body: unknown = {}) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    redirect: "error",
  });
  if (!response.ok)
    throw new Error(response.status === 401 ? "denied" : "offline");
  return response.json();
}

function Team() {
  const heading = useRef<HTMLHeadingElement>(null);
  const [session, setSession] = useState<Session | null>();
  const [busy, setBusy] = useState(true);
  const [invite, setInvite] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const supported =
    typeof PublicKeyCredential !== "undefined" &&
    !!PublicKeyCredential.parseCreationOptionsFromJSON &&
    !!PublicKeyCredential.parseRequestOptionsFromJSON &&
    !!PublicKeyCredential.prototype.toJSON;

  async function act(
    action: "refresh" | "login" | "register" | "logout",
    code?: string,
  ) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (action === "logout") {
        await post("/sign-out");
        setSession(null);
        return;
      }
      if (action === "login" || action === "register") {
        const options = await post("/begin", { code });
        const key =
          action === "register"
            ? await navigator.credentials.create({
                publicKey:
                  PublicKeyCredential.parseCreationOptionsFromJSON(options),
              })
            : await navigator.credentials.get({
                publicKey:
                  PublicKeyCredential.parseRequestOptionsFromJSON(options),
              });
        if (!key) throw new Error("cancelled");
        if (action === "login") setSession(undefined);
        await post("/finish", key);
        if (action === "register") {
          setInvite(false);
          setMessage("Passkey saved. Sign in to confirm it works.");
          return;
        }
      }
      const current = await post("/session");
      setSession(current);
      if (!current && (action === "login" || (session && action === "refresh")))
        setMessage("Session ended. Sign in again.");
    } catch (e) {
      if (action === "refresh" || action === "logout") setSession(undefined);
      if (action === "login" && e instanceof Error && e.message === "denied")
        setSession(null);
      setError(
        e instanceof DOMException ||
          (e instanceof Error && e.message === "cancelled")
          ? "Passkey request cancelled or unavailable. Try again with a compatible device."
          : e instanceof Error && e.message === "denied"
            ? invite
              ? "Check your invitation code or ask your operator for a new one."
              : "Couldn’t verify this passkey. Try another or contact your operator."
            : action === "logout"
              ? "Sign-out unconfirmed. Check your connection and try again."
              : "Can’t reach the team server. Check your connection and try again.",
      );
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void act("refresh");
  }, []);
  useEffect(() => {
    if (invite || session) heading.current?.focus();
  }, [invite, session]);
  return (
    <main className="grid min-h-dvh place-items-center bg-base-200 p-4">
      <section className="w-full min-w-0 max-w-md rounded-box border border-base-300 bg-base-100 p-6 sm:p-9">
        <div className="mb-7 flex items-center gap-2 font-semibold">
          <AudioLines className="text-primary" aria-hidden />
          Agent Studio
        </div>
        <h1 ref={heading} tabIndex={-1}>
          {session !== null
            ? "Team access"
            : invite
              ? "Create a passkey"
              : "Sign in to your team"}
        </h1>
        <div className="mt-3 space-y-4">
          {message && (
            <p role="status" className="text-primary">
              {message}
            </p>
          )}
          {error && (
            <p role="alert" className="text-error">
              {error}
            </p>
          )}
          {session !== null ? (
            <>
              {session ? (
                <>
                  <p className="wrap-anywhere">
                    Signed in as{" "}
                    <strong>
                      {session.label}@{session.org}
                    </strong>
                  </p>
                  <h2>Environments you can view</h2>
                  {session.scopes.length ? (
                    <ul className="divide-y divide-base-300">
                      {session.scopes.map(([project, env]) => (
                        <li
                          className="py-2 font-mono wrap-anywhere"
                          key={project + "/" + env}
                        >
                          {project} / {env}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p>Ask your operator to grant project access.</p>
                  )}
                </>
              ) : (
                <p role="status">
                  {busy ? "Checking your session…" : "Session status unknown."}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() => act("refresh")}
                >
                  {session ? "Refresh access" : "Retry"}
                </button>
                <button
                  className="btn btn-ghost"
                  disabled={busy}
                  onClick={() => act("logout")}
                >
                  Sign out
                </button>
              </div>
            </>
          ) : !supported ? (
            <p>Open this address in a current browser with passkey support.</p>
          ) : (
            <>
              {invite ? (
                <form
                  className="space-y-4"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void act(
                      "register",
                      String(new FormData(e.currentTarget).get("code")).trim(),
                    );
                  }}
                >
                  <label className="block font-medium">
                    Invitation code
                    <input
                      name="code"
                      className="input mt-2 w-full"
                      required
                      autoComplete="off"
                      type="password"
                      aria-describedby="hint"
                    />
                  </label>
                  <p className="muted" id="hint">
                    Use the private code from your operator within 15 minutes.
                    Your device will ask you to confirm.
                  </p>
                  <button className="btn btn-primary w-full" disabled={busy}>
                    Create passkey
                  </button>
                </form>
              ) : (
                <>
                  <p>
                    Use your device, password manager or security key to confirm
                    your identity.
                  </p>
                  <button
                    className="btn btn-primary w-full"
                    disabled={busy}
                    onClick={() => act("login")}
                  >
                    <Fingerprint aria-hidden />
                    Sign in with a passkey
                  </button>
                </>
              )}
              <button
                className="btn btn-ghost w-full"
                disabled={busy}
                onClick={() => {
                  setInvite(!invite);
                  setError("");
                  setMessage("");
                }}
              >
                {invite ? "Back to sign-in" : "Use an invitation code"}
              </button>
            </>
          )}
        </div>
      </section>
    </main>
  );
}
if (location.protocol === "https:" && location.pathname === "/") {
  const scheme = matchMedia("(prefers-color-scheme: dark)");
  const theme = () => {
    document.documentElement.dataset.theme = scheme.matches ? "night" : "day";
  };
  theme();
  scheme.addEventListener("change", theme);
  createRoot(document.getElementById("root")!).render(<Team />);
}
