import { useEffect, useState } from "react";
import { api } from "./types";
import { Modal } from "./editor";

export function CallOutputs({ path }: { path: string }) {
  const [open, show] = useState(false);
  return (
    <>
      <button className="linkbtn" onClick={() => show(true)}>
        View structured outputs
      </button>
      {open && <Preview path={path} close={() => show(false)} />}
    </>
  );
}

function Preview({ path, close }: { path: string; close: () => void }) {
  const [text, setText] = useState("");
  const [error, fail] = useState("");
  useEffect(() => {
    api<{ json: string }>(path, {})
      .then((data) => setText(data.json))
      .catch((error) => fail(error.message));
  }, [path]);
  return (
    <Modal title="Vapi structured outputs" close={close}>
      <div className="space-y-3 p-5">
        <p>
          Untrusted provider data. Studio doesn’t save this preview or use it
          for grading.
        </p>
        {error ? (
          <p role="alert" className="text-error">
            {error}
          </p>
        ) : text ? (
          <pre
            role="group"
            aria-label="Structured output JSON"
            className="cardline p-3 text-sm"
          >
            {text}
          </pre>
        ) : (
          <p role="status">Reading outputs from Vapi…</p>
        )}
      </div>
    </Modal>
  );
}
