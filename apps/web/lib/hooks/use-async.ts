"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage } from "@/lib/api/client";

export interface AsyncState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
}

export interface AsyncResource<T> extends AsyncState<T> {
  /** Re-run the loader. Safe to call from event handlers. */
  reload: () => Promise<void>;
  /** Replace the cached value without a round-trip. */
  setData: (value: T | null) => void;
}

/**
 * Load data on mount and expose a manual `reload`.
 *
 * The backend may not be running (it is a separate service), so a failure is
 * a normal, renderable state — never a thrown error that blanks the page.
 */
export function useAsync<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[] = [],
  enabled = true,
): AsyncResource<T> {
  const [state, setState] = useState<AsyncState<T>>({
    data: null,
    error: null,
    loading: true,
  });

  const loaderRef = useRef(loader);
  useEffect(() => {
    loaderRef.current = loader;
  });

  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const run = useCallback(async (signal: AbortSignal) => {
    setState((previous) => ({ ...previous, loading: true, error: null }));
    try {
      const data = await loaderRef.current(signal);
      if (signal.aborted || !mountedRef.current) return;
      setState({ data, error: null, loading: false });
    } catch (error) {
      if (signal.aborted || !mountedRef.current) return;
      setState({ data: null, error: errorMessage(error), loading: false });
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    void run(controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, ...deps]);

  const reload = useCallback(async () => {
    const controller = new AbortController();
    await run(controller.signal);
  }, [run]);

  const setData = useCallback((value: T | null) => {
    setState((previous) => ({ ...previous, data: value }));
  }, []);

  return { ...state, reload, setData };
}
