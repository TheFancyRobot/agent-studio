import { useLayoutEffect, useRef, useState } from "react";
import type { Project } from "./types";

export const roles = {
  target: "Chat target",
  caller: "Simulated caller",
  judge: "Judge",
  tts: "Caller voice",
  stt: "Reply transcription",
};
export type Role = keyof typeof roles;
export type Account = Project["accounts"][number];
export const accountName = (a: Account) => a.provider + "." + a.name;
export function keyName(role: string) {
  const [kind, name] = role.split(".");
  return roles[kind as Role] + (name ? " · " + name : " inference key");
}

export type Edit =
  | {
      kind: "role";
      role: Role;
      saved?: Project["integrations"][string];
      managed: boolean;
      remove?: boolean;
    }
  | { kind: "account"; account?: Account; remove?: boolean }
  | {
      kind: "key";
      role: string;
      slot: Project["inference_keys"][string];
      remove?: boolean;
    };

export function keyEdit(
  role: string,
  slot: Project["inference_keys"][string],
): Edit {
  return {
    kind: "key",
    role,
    slot,
    remove: !!slot.saved_provider && !slot.active,
  };
}
type Receipt = { message: string; transcription?: string };

export function useSettingsEdit(
  project: Project,
  refreshSettings: () => Promise<void>,
  initialKey?: string,
) {
  const [active, edit] = useState<Edit | undefined>(() =>
    initialKey &&
    project.credentials_enabled &&
    project.inference_keys[initialKey]
      ? keyEdit(initialKey, project.inference_keys[initialKey])
      : undefined,
  );
  const [busy, lock] = useState(false);
  const [error, fail] = useState("");
  const [receipt, report] = useState<Receipt>();
  const [stale, markStale] = useState(false);
  const [discard, setDiscard] = useState<() => void>();
  const lastField = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const field = lastField.current;
    if (!discard && field) {
      // Loading the catalog replaces the manual model field with a combobox.
      (field.isConnected ? field : document.getElementById(field.id))?.focus();
    }
  }, [discard]);
  const focus = useRef<string[]>(initialKey ? ["key-field-" + initialKey] : []);

  useLayoutEffect(() => {
    if (busy) return;
    if (error) {
      document.getElementById("settings-edit-error")?.focus();
      return;
    }
    if (stale) {
      document.getElementById("refresh-settings")?.focus();
      return;
    }
    // A newly saved local transcription service can have its own consent prompt.
    if (
      receipt?.transcription &&
      project.transcription_setup?.length &&
      receipt.transcription === project.integrations.stt?.revision
    )
      focus.current = [];
    for (const id of focus.current) {
      const node = document.getElementById(id);
      if (node) {
        node.focus();
        break;
      }
    }
    focus.current = [];
  }, [active, busy, stale, receipt, error]);

  function clear() {
    lastField.current = null;
    fail("");
    report(undefined);
    edit(undefined);
  }
  function leave(next: () => void) {
    if (busy) return;
    const proceed = () => {
      clear();
      next();
    };
    if (active && lastField.current) setDiscard(() => proceed);
    else proceed();
  }
  function open(next: Edit, enter?: () => void) {
    if (stale) return;
    if (
      next.kind === "key" &&
      active?.kind === "key" &&
      active.role === next.role
    ) {
      document.getElementById("key-field-" + next.role)?.focus();
      return;
    }
    leave(() => {
      enter?.();
      edit(next);
    });
  }
  function finish() {
    if (!active) focus.current = ["storage-preference"];
    if (active?.kind === "role")
      focus.current = ["role-" + active.role, "role-heading-" + active.role];
    if (active?.kind === "key")
      focus.current = ["key-" + active.role, "key-heading-" + active.role];
    if (active?.kind === "account") {
      const a = active.account;
      const i = a
        ? project.accounts.findIndex(
            (row) => accountName(row) === accountName(a),
          )
        : -1;
      focus.current = [
        ...(a
          ? [(active.remove ? "remove-" : "manage-") + accountName(a)]
          : []),
        ...(a ? [project.accounts[i + 1], project.accounts[i - 1]] : [])
          .filter(Boolean)
          .map((row) => "remove-" + accountName(row)),
        "add-account",
      ];
    }
    clear();
  }
  async function refresh() {
    lock(true);
    try {
      await refreshSettings();
      markStale(false);
    } catch {
      markStale(true);
    } finally {
      lock(false);
    }
  }
  async function save(write: () => Promise<Receipt>) {
    if (busy || stale) return;
    lock(true);
    fail("");
    let result;
    try {
      result = await write();
    } catch (e) {
      fail((e as Error).message);
      lock(false);
      return;
    }
    // Never replay a successful credential mutation to repair a failed read.
    finish();
    report(result);
    await refresh();
  }
  return {
    active,
    open,
    leave,
    finish,
    save,
    busy,
    error,
    fail,
    receipt,
    stale,
    refresh,
    discard,
    setDiscard,
    markDirty: (field: Element | null = document.activeElement) => {
      if (active && field instanceof HTMLElement) lastField.current = field;
    },
  };
}
export type Editor = ReturnType<typeof useSettingsEdit>;
