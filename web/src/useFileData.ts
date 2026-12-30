import { useEffect, useState } from "react";
import { api } from "./types";

export function useFileData<T>(url: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!url) return;
    const abort = new AbortController();
    api<T>(url, undefined, "GET", false, abort.signal)
      .then(setData)
      .catch((e) => {
        if (!abort.signal.aborted) setError(e.message);
      });
    return () => abort.abort();
  }, [url]);
  return { data, error, setData };
}
