"use client";

import { useCallback, useEffect, useState } from "react";

const STORAGE_KEY = "purple-scanner.selected-watchlist-id";

function readStored(): number | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = Number.parseInt(raw, 10);
    return Number.isFinite(parsed) ? parsed : null;
  } catch {
    // Private-mode browsers can throw on localStorage access.
    return null;
  }
}

/**
 * The watchlist the user is currently working with, remembered across pages
 * and reloads. Reading is deferred to an effect so server and first client
 * render agree.
 */
export function useSelectedWatchlist() {
  const [watchlistId, setWatchlistIdState] = useState<number | null>(null);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    setWatchlistIdState(readStored());
    setHydrated(true);
  }, []);

  const setWatchlistId = useCallback((id: number | null) => {
    setWatchlistIdState(id);
    if (typeof window === "undefined") return;
    try {
      if (id === null) window.localStorage.removeItem(STORAGE_KEY);
      else window.localStorage.setItem(STORAGE_KEY, String(id));
    } catch {
      // Persisting is best-effort; the in-memory value still works.
    }
  }, []);

  return { watchlistId, setWatchlistId, hydrated };
}
