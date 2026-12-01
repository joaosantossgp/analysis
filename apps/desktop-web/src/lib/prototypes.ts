/**
 * Prototype registry for the dev panel's Prototype row (dev builds only).
 *
 * A prototype registers by adding a `<Screen>.prototype.ts` file anywhere under
 * `src/` that exports `prototype: Prototype`, next to the screen it prototypes.
 * The screen reads its active variant with `usePrototypeVariant(id)`; nothing
 * else needs wiring. See docs/agents/skills.md ("UI prototypes").
 */
export type Prototype = {
  /** Unique id; also names the stored variant choice. */
  id: string;
  /** The screen being prototyped, as the panel lists it. */
  screen: string;
  /** The app route the panel opens to show the screen, e.g. "/empresas". */
  route: string;
  /** The design question the variants answer. */
  question: string;
  /** Variant keys in display order; the first is the default. */
  variants: readonly [string, ...string[]];
};

export function prototypesFrom(modules: Record<string, { prototype: Prototype }>): Prototype[] {
  return Object.values(modules)
    .map((module) => module.prototype)
    .sort((a, b) => a.screen.localeCompare(b.screen));
}

/** `import.meta.env.DEV` is a compile-time constant: a production build has no registry entries. */
export const PROTOTYPES: Prototype[] = import.meta.env.DEV
  ? prototypesFrom(import.meta.glob<{ prototype: Prototype }>("/src/**/*.prototype.ts", { eager: true }))
  : [];
