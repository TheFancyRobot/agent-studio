import { useEffect, useImperativeHandle, type Ref } from "react";

export type WorkspaceDraft = {
  canLeave: () => boolean;
  state: unknown;
  url: string;
};

export function useWorkspaceDraft(
  draftRef: Ref<WorkspaceDraft>,
  busy: boolean,
  dirty: boolean,
  warning: string,
) {
  function canLeave() {
    return !busy && (!dirty || window.confirm(warning));
  }
  useImperativeHandle(draftRef, () => ({
    canLeave,
    state: window.history.state,
    url: location.href,
  }));
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  return canLeave;
}
