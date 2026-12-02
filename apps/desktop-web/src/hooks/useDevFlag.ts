import { useSyncExternalStore } from "react";

import { DEV_FLAGS, type DevFlag } from "@/lib/devFlags";

// Local storage, not memory: a flag stays on across reloads and app restarts until turned off.
const STORAGE_PREFIX = "cvm_dev_flag.";
const CHANGE_EVENT = "cvm-dev-flag";

let active: DevFlag[] | undefined;

/** Turns dev flag `id` on or off, for every feature, the dev panel and the status strip. */
export function setDevFlag(id: string, on: boolean): void {
  if (on) window.localStorage.setItem(STORAGE_PREFIX + id, "on");
  else window.localStorage.removeItem(STORAGE_PREFIX + id);
  active = undefined;
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => window.removeEventListener(CHANGE_EVENT, onChange);
}

const NONE: DevFlag[] = [];

// Cached so the snapshot stays the same array until a flag changes. No window (server render): no flag is on.
function read(): DevFlag[] {
  if (typeof window === "undefined") return NONE;
  return (active ??= DEV_FLAGS.filter((flag) => window.localStorage.getItem(STORAGE_PREFIX + flag.id) === "on"));
}

/** The declared dev flags that are on, in declaration order (dev panel and status strip). */
export function useActiveDevFlags(): DevFlag[] {
  return useSyncExternalStore(subscribe, read, read);
}

function useDevBuildFlag(id: string): boolean {
  return useActiveDevFlags().some((flag) => flag.id === id);
}

/** Whether declared dev flag `id` is on. Always false in production builds, which keep no flag state. */
export const useDevFlag: (id: string) => boolean = import.meta.env.DEV ? useDevBuildFlag : () => false;
