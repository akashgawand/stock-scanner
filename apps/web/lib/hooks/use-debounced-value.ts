"use client";

import { useEffect, useState } from "react";

/**
 * Delay propagating `value` until it has been stable for `delayMs`.
 * Used to keep server-side instrument search to one request per pause in
 * typing rather than one per keystroke.
 */
export function useDebouncedValue<T>(value: T, delayMs = 300): T {
  const [debounced, setDebounced] = useState(value);

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);

  return debounced;
}
