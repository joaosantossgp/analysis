import { useSyncExternalStore } from "react";

import { PROTOTYPES } from "@/lib/prototypes";

// The choice lives in local storage, not a `?variant=` param: the HashRouter keeps the param inside the
// hash, so the next navigation drops it, while the dev panel steps variants from any route.
const STORAGE_PREFIX = "cvm_prototype_variant.";
const CHANGE_EVENT = "cvm-prototype-variant";

/** Makes `key` the active variant of prototype `id`, for every screen and the dev panel. */
export function choosePrototypeVariant(id: string, key: string): void {
  window.localStorage.setItem(STORAGE_PREFIX + id, key);
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGE_EVENT, onChange);
  return () => window.removeEventListener(CHANGE_EVENT, onChange);
}

function useDevPrototypeVariant(id: string): string | undefined {
  const read = () => {
    const prototype = PROTOTYPES.find((p) => p.id === id);
    if (!prototype) return undefined;
    const stored = typeof window === "undefined" ? null : window.localStorage.getItem(STORAGE_PREFIX + id);
    return stored !== null && prototype.variants.includes(stored) ? stored : prototype.variants[0];
  };
  return useSyncExternalStore(subscribe, read, read);
}

/**
 * The active variant key of the registered prototype `id`: the panel's choice, else its first variant.
 * `undefined` when `id` is not registered, and always in production builds, which keep no prototype state.
 */
export const usePrototypeVariant: (id: string) => string | undefined = import.meta.env.DEV
  ? useDevPrototypeVariant
  : () => undefined;
