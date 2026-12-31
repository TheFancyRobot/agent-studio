import { useState, type Ref } from "react";
import { FormResult, Modal } from "./editor";
import { useWorkspaceDraft, type WorkspaceDraft } from "./useWorkspaceDraft";

export type Checkout = {
  id: string;
  name: string;
  current: boolean;
  port: number | null;
  can_close?: boolean;
};

export function workspaceUrl(port: number) {
  if (!Number.isInteger(port) || port < 1 || port > 65535)
    throw new Error("Refresh the workspace list and try again.");
  return "http://" + location.hostname + ":" + port + "/";
}

const steps = {
  open: ["Open workspace", "Try again"],
  create: ["Set up encryption", "Encrypt and open"],
  unlock: ["Unlock workspace", "Unlock and open"],
  close: ["Close workspace", "Close and return"],
};
export type Action = keyof typeof steps;

export function WorkspaceAccess({
  row,
  action,
  busy,
  error,
  submit,
  close,
  draftRef,
}: {
  row: Checkout;
  action: Action;
  busy: boolean;
  error: string;
  submit: (fields: FormData) => void;
  close: () => void;
  draftRef: Ref<WorkspaceDraft>;
}) {
  const [issue, warn] = useState("");
  useWorkspaceDraft(draftRef, busy, false, "");
  const create = action === "create";
  const closing = action === "close";
  const [title, label] = steps[action];
  return (
    <Modal title={title} close={close} busy={busy}>
      <form
        className="editor-body p-4 space-y-4"
        id="workspace-access"
        method="post"
        onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const fields = new FormData(form);
          if (create) {
            const password = String(fields.get("passphrase"));
            if (Array.from(password.trim()).length < 12)
              return warn("Use at least 12 characters.");
            if (password !== fields.get("confirmation"))
              return warn("Passphrases do not match.");
          }
          warn("");
          form.reset();
          submit(fields);
        }}
      >
        <p>
          <strong className="whitespace-pre-wrap">{row.name}</strong>{" "}
          <span className="muted font-mono">{row.id.slice(0, 8)}</span>
        </p>
        {closing && (
          <p>
            This stops the workspace for all tabs and returns you to the
            original workspace. Your files and history stay on this machine.
          </p>
        )}
        {create && (
          <p id="encryption-hint">
            Use at least 12 characters to protect this workspace’s history and
            saved accounts. Keep a copy somewhere safe. Studio can’t recover a
            lost passphrase.
          </p>
        )}
        {(create || action === "unlock") && (
          <label className="field">
            {create ? "New passphrase" : "Passphrase"}
            <input
              className="input w-full"
              name="passphrase"
              type="password"
              required
              maxLength={4096}
              autoComplete={create ? "new-password" : "current-password"}
              aria-describedby={create ? "encryption-hint" : undefined}
              autoFocus
              disabled={busy}
            />
          </label>
        )}
        {create && (
          <label className="field">
            Confirm passphrase
            <input
              className="input w-full"
              name="confirmation"
              type="password"
              required
              maxLength={4096}
              autoComplete="new-password"
              disabled={busy}
            />
          </label>
        )}
      </form>
      <div className="p-4 space-y-3 border-t border-base-300">
        {busy && (
          <p role="status">
            {closing ? "Closing workspace…" : "Opening workspace…"}
          </p>
        )}
        {(issue || error) && (
          <FormResult role="alert">{issue || error}</FormResult>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <button className="btn btn-ghost" disabled={busy} onClick={close}>
            Cancel
          </button>
          {(action !== "open" || error) && (
            <button
              className="btn btn-primary"
              type="submit"
              form="workspace-access"
              disabled={busy}
            >
              {label}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
