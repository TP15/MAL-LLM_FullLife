import { useEffect, useRef } from "react";

/**
 * Calls ``reset`` whenever a dialog opens, so a form never shows what was typed before it was cancelled or
 * submitted. Resetting on open (not on close) keeps the content visible while the dialog animates out.
 */
export function useResetOnOpen(open: boolean, reset: () => void): void {
  const latest = useRef(reset);
  latest.current = reset;
  useEffect(() => {
    if (open) latest.current();
  }, [open]);
}
