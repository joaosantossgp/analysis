/**
 * The Hairline kernel, typed only as far as the app's TypeScript calls it. Figures are plain
 * JavaScript written against the index comment at the top of kernel.js.
 */
declare const HL: {
  /** Adds the kernel's stylesheet to the document, once. */
  inject(root: Document): void;
  /** Creates one svg element under `parent`. */
  mk(tag: string, attrs: Record<string, string>, parent: Element): SVGElement;
  /** Overrides what the kernel read from the system: true holds every figure still. */
  setReducedMotion(on: boolean): void;
};
export default HL;

/** What a figure module default-exports: the same object the skill's `hairline({ … })` call takes. */
export type HairlineFigure = {
  name: string;
  means: string;
  /** The figure's one number at intensity 0, 0.5 and 1; the middle value is the default. */
  range: [number, number, number];
  mount(
    host: { stage: HTMLElement; svg: SVGElement; read: { textContent: string | null } },
    value: number,
  ): { set(value: number): void; destroy(): void };
};
