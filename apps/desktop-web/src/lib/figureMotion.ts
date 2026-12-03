import { useSyncExternalStore } from "react";

/**
 * Whether the app's line figures animate. "system" follows the operating system's
 * animation setting (reduced motion holds them still); "always" animates them regardless.
 * A per-computer preference, kept in local storage.
 */
export type FigureMotion = "system" | "always";

const KEY = "cvm:figures:motion";
const CHANGE_EVENT = "cvm-figure-motion";

export function readFigureMotion(): FigureMotion {
  try {
    return globalThis.localStorage?.getItem(KEY) === "always" ? "always" : "system";
  } catch {
    return "system";
  }
}

export function saveFigureMotion(value: FigureMotion): void {
  try {
    window.localStorage.setItem(KEY, value);
  } catch {
    // Storage unavailable: the choice lasts until the window closes.
  }
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => window.removeEventListener(CHANGE_EVENT, onChange);
}

export function useFigureMotion(): FigureMotion {
  return useSyncExternalStore(subscribe, readFigureMotion, () => "system");
}
