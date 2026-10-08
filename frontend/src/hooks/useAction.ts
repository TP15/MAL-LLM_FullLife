import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ApiError } from "@/lib/api";

/** Long-running request with elapsed time, cancel (abort) and error toasts (UI spec §9, §11). */
export function useAction() {
  const [running, setRunning] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null); // last failure, shown inline until the next action
  const [started, setStarted] = useState(0);
  const [now, setNow] = useState(0);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [running]);

  const run = useCallback(async <T,>(label: string, action: (signal: AbortSignal) => Promise<T>): Promise<T | undefined> => {
    controller.current = new AbortController();
    setError(null);
    setRunning(label);
    setStarted(Date.now());
    setNow(Date.now());
    try {
      return await action(controller.current.signal);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        toast.info("Request cancelled", { description: "The server may still finish the step; reload to see its result." });
      } else {
        notifyError(error);
        setError(error);
      }
      return undefined;
    } finally {
      setRunning(null);
      controller.current = null;
    }
  }, []);

  const cancel = useCallback(() => controller.current?.abort(), []);
  const clearError = useCallback(() => setError(null), []);
  return { run, running, elapsed: running ? now - started : 0, cancel, error, clearError };
}

export function notifyError(error: unknown): void {
  if (error instanceof ApiError) {
    toast.error(error.friendly, { description: error.friendly !== error.message ? `${error.code}: ${error.message}` : error.code });
  } else {
    toast.error("Request failed", { description: error instanceof Error ? error.message : String(error) });
  }
}
