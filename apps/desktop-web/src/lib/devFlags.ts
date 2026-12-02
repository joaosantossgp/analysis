/**
 * Dev flags (GLOSSARY "Dev flag"): dev-only switches that make an unfinished,
 * otherwise unreachable part of a large implementation reachable in dev mode.
 *
 * Declare a flag here; the feature reads it with `useDevFlag(id)`
 * (`src/hooks/useDevFlag.ts`), which is always false in production builds, and
 * the dev panel's Dev flags row toggles it. Remove the flag, and its checks,
 * in the `ships:release` ticket that makes the feature reachable.
 * See docs/dev-runtime-and-data-paths.md ("Dev flags").
 */
export type DevFlag = {
  /** Unique id; the feature passes it to `useDevFlag`. */
  id: string;
  /** The name the dev panel and the status strip show. */
  label: string;
  /** The GitHub issue that owns the unfinished feature. */
  issue: number;
};

export const DEV_FLAGS: DevFlag[] = [{ id: "settings-v2", label: "Settings v2", issue: 701 }];
