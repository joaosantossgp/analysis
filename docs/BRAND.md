# Brand Identity & Visual Direction (AI Reference)

Compact, machine-parseable brand specification for **Analytics**.
For implemented Vite desktop UI component rules, see [DESIGN.md](DESIGN.md).
For the human-readable Portuguese editorial guide, see [Analytics-Direcao-Visual.pdf](brand/Analytics-Direcao-Visual.pdf).

> **Scope note:** This file defines the canonical brand mark, logo rationale, color tokens, typography, and light-surface companion palette. The desktop dark tokens below mirror the live implementation in `apps/desktop-web/src/index.css`. The desktop app draws the mark inline in `apps/desktop-web/src/components/shell/TopBar.tsx` and reads `docs/brand/assets/analytics.ico` in place from `desktop/app.spec` (exe, window, taskbar) and `desktop/installer.iss` (`Setup.exe`); moving that file breaks the release build.

## 1. Brand Thesis & Tone

- **Product:** Analytics — a local-first Windows desktop workbench for financial analysis of Brazilian public companies (CVM DFP/ITR filings in SQLite, audit-ready Excel exports, offline-first).
- **Core attributes:** `trustworthy`, `sober`, `minimalist` (*confiança, sobriedade, minimalismo*).
- **Color budget:** ~90% calibrated neutral surfaces, ~6% text and 1 px structural lines, ≤ 4% brand orange and semantic signals.
- **Visual posture:** Precision analytical instrument — silent during deep reading, unmistakable when signaling focus, state, or financial sign.

### Hard Anti-Patterns (Never Do)
- Never use generic financial clichés: upward green arrows, magnifying glasses, trading candlesticks, swooshes, or currency emblems.
- Never copy proprietary financial terminal marks or visual identities (`docs/DESIGN.md`).
- Never place dark-mode `#ff7a1a` directly on light backgrounds (contrast is `2.43–2.61:1`, failing WCAG AA). Always switch to `#e0660a` (graphical mark/accent) or `#b54a08` (small text/links).
- Never stretch, skew, recolor all bars, or add gradients, glow, drop shadows, or glassmorphism to the logo.
- Never hide missing, stale, partial, or failed data states for visual minimalism, and never turn missing numeric values into `0` (use em-dash `—`).
- Never invent a second CSS token vocabulary outside `apps/desktop-web/src/index.css` semantic role names.

## 2. Logo System & Design Rationale

**Approved mark:** **Ponte** (`bridge`) — three solid vertical columns drawn as a bridge chart: opening value, floating change and closing total, with tempered corners and a single orange accent on the total. It replaced the earlier three ascending bars ("Série Pura"), which read as Google Analytics and as a rising-chart cliché; never draw the mark as three bars rising from one baseline.

### Rationale (Why It Looks This Way)
1. **Bridge chart (`20 + 24 = 44` on a `64×64` grid):** Three identical `12 u` wide columns separated by uniform `4 u` gutters. The first is the opening value (`20 u`), the middle one floats as the change (`24 u`) and the third closes on the total (`44 u`). The heights add up inside the mark.
2. **Floating middle column:** It starts where the first column ends (`y = 34`) and rises to the top of the third (`y = 10`). The first and third columns stand on the baseline (`y = 54`). This is the analyst's own figure for explaining how one number becomes another.
3. **Solid mass with tempered corners (`rx = 2.5`):** Avoids hairline collapse at `16×16 px` on Windows taskbars while softening raw brutalist sharpness without losing institutional gravitas.
4. **Two neutral columns + third column in brand orange:** Neutral columns hold the opening value and the change; the single orange column marks the analytical focal point (current period / synthesis / decision) using the exact accent token of the desktop UI.
5. **Wordmark (`ANALYTICS`):** Uppercase `Inter` SemiBold (`600`), `+0.13em` tracking (`letter-spacing: 3.12` at `24px`), establishing calm institutional authority distinct from `JetBrains Mono` data cells.

### Geometry, Clearspace & Minimum Sizes
- **Master grid:** `viewBox="0 0 64 64"`, active bounds `x: 10..54`, `y: 10..54` (`10 u` uniform safe margin).
- **Reference unit:** `x = 12 u` (width of one column).
- **Bar coordinates (`64×64`):**
  - Bar 1 (neutral): `x="10" y="34" width="12" height="20" rx="2.5"`
  - Bar 2 (neutral, floating): `x="26" y="10" width="12" height="24" rx="2.5"`
  - Bar 3 (accent): `x="42" y="10" width="12" height="44" rx="2.5"`
- **App icon tile (`analytics-icon-app.svg`):** `64×64` rounded square (`x="1" y="1" width="62" height="62" rx="12" fill="#0a0a0a" stroke="#2a2a2a" stroke-width="2"`) with the exact even-integer columns (`x="10, 26, 42"`, `width="12"`, `y="34, 10, 10"`, `height="20, 24, 44"`, `rx="2.5"`) so `32`, `64`, `128`, `256`, `512`, and `1024 px` renders stay pixel-snapped without sub-pixel edge blur (`24` and `48 px` `.ico`/PNG frames use a matching `24×24` integer grid: `x="4, 10, 16"`, `width="4"`, `y="12, 4, 4"`, `height="8, 8, 16"`).
- **16 px optical master (`favicon.svg`):** Integer-snapped `viewBox="0 0 16 16"` (`x="3, 7, 11"`, `width="2"`, `y="8, 3, 3"`, heights `5 / 5 / 10`, `rx="0.5"`) inside `#0a0a0a` tile (`rx="3"`, `stroke="#2a2a2a"`) to eliminate sub-pixel blur.
- **Clearspace:** Minimum `1x` empty margin around mark and lockups. Horizontal mark-to-wordmark gap ≈ `1.15x`.
- **Minimum sizes:** `16×16 px` OS icon/favicon (`favicon.svg` / `analytics.ico`), `18×18 px` desktop TopBar mark, `112 px` wide horizontal lockup, `72 px` wide stacked lockup, `6 mm` print mark / `24 mm` print lockup.
- **Lockup SVG font note:** Exported lockup SVGs declare `Inter` (`apps/desktop-web/public/fonts/Inter-Variable.woff2`) with system sans fallbacks; high-DPI lockup PNGs and the Brand PDF embed genuine `Inter` glyphs directly.

### Surface-to-Asset Decision Table

| Context / Surface | Required Asset | Mark Colors |
|---|---|---|
| Desktop TopBar / dark surfaces (`#000000`–`#141414`) | `docs/brand/assets/analytics-mark-dark.svg` | `#e6e6e6` + `#ff7a1a` |
| Light editorial surfaces (`#F6F7F9`, `#FFFFFF`) | `docs/brand/assets/analytics-mark-light.svg` | `#0D1117` + `#e0660a` |
| Dark header / dark cover horizontal lockup | `docs/brand/assets/analytics-lockup-horizontal-dark.svg` | `#e6e6e6` + `#ff7a1a` |
| Light PDF / docs / landing horizontal lockup | `docs/brand/assets/analytics-lockup-horizontal-light.svg` | `#0D1117` + `#e0660a` |
| Square avatar / narrow vertical dark lockup | `docs/brand/assets/analytics-lockup-stacked-dark.svg` | `#e6e6e6` + `#ff7a1a` |
| Square avatar / narrow vertical light lockup | `docs/brand/assets/analytics-lockup-stacked-light.svg` | `#0D1117` + `#e0660a` |
| Windows `.exe` / installer / taskbar (`16–256 px`) | `docs/brand/assets/analytics.ico` | Tile `#0a0a0a` + `#2a2a2a` |
| Web favicon (`16 px` pixel-snapped) | `docs/brand/assets/favicon.svg` | Tile `#0a0a0a` + `#2a2a2a` |
| 1-color monochrome on light / B&W print | `docs/brand/assets/analytics-mark-mono-black.svg` | `#0D1117` |
| 1-color monochrome on dark / photography | `docs/brand/assets/analytics-mark-mono-white.svg` | `#FFFFFF` |

## 3. Color System

### 3.1 Implemented Dark Desktop Tokens (Source of Truth: `apps/desktop-web/src/index.css`)

| Group | CSS Variable | Hex | Role |
|---|---|---|---|
| Surfaces | `--color-surface-0` | `#000000` | TopBar, StatusStrip, deep chrome |
| Surfaces | `--color-surface-1` | `#0a0a0a` | Main workspace canvas, app icon tile |
| Surfaces | `--color-surface-2` | `#141414` | Panels, inputs, table headers |
| Surfaces | `--color-surface-3` | `#1c1c1c` | Active tab, selected table row |
| Surfaces | `--color-surface-4` | `#242424` | Elevated hover / active control |
| Borders | `--color-border-subtle` | `#1f1f1f` | Row dividers, chrome separators |
| Borders | `--color-border-default` | `#2a2a2a` | Primary 1 px component borders |
| Borders | `--color-border-strong` | `#3a3a3a` | Emphasized frames, Hairline outer frame |
| Borders | `--color-border-focus` | `#ff7a1a` | Keyboard focus ring |
| Text | `--color-text-primary` | `#e6e6e6` | Primary text and dark brand bars (`16.83:1` on `#000`) |
| Text | `--color-text-secondary` | `#b3b3b3` | Secondary labels and prose |
| Text | `--color-text-tertiary` | `#707070` | Muted metadata, inactive chrome |
| Text | `--color-text-disabled` | `#4a4a4a` | Disabled text / Hairline mid-stroke |
| Text | `--color-text-inverse` | `#0a0a0a` | Text on `#ff7a1a` primary CTA (`7.59:1`) |
| Action | `--color-action-primary` | `#ff7a1a` | Primary action, active nav, dark brand accent (`8.05:1` on `#000`) |
| Action | `--color-action-primary-hover` | `#ff9040` | Primary button hover |
| Action | `--color-action-primary-active` | `#e0660a` | Pressed state; also light-surface graphical mark orange |
| Action | `--color-action-muted` | `#b54a08` | Muted orange; also light-surface accessible text orange |
| State | `--color-state-ok` | `#4ade80` | Operational OK / synced |
| State | `--color-state-warn` | `#fbbf24` | Stale / partial / warning |
| State | `--color-state-err` | `#f87171` | Failed / error |
| State | `--color-state-info` | `#60a5fa` | Informational notice |
| Numeric | `--color-num-pos` | `#22c55e` | Positive financial value |
| Numeric | `--color-num-neg` | `#ef4444` | Negative financial value |
| Numeric | `--color-num-neutral` | `#a3a3a3` | Neutral / zero / unchanged metric |
| Numeric | `--color-num-flag-high` | `#fbbf24` | Outlier / high QA flag |
| Numeric | `--color-num-flag-low` | `#fb923c` | Low QA flag |
| Identifier | `--color-id-ticker` | `#22d3ee` | Tickers and CVM identifiers |
| Identifier | `--color-id-link` | `#67e8f9` | Interactive identifier links |
| Charts | `--color-chart-1` | `#22d3ee` | Discrete series 1 |
| Charts | `--color-chart-2` | `#fbbf24` | Discrete series 2 |
| Charts | `--color-chart-3` | `#4ade80` | Discrete series 3 |
| Charts | `--color-chart-4` | `#f472b6` | Discrete series 4 |
| Charts | `--color-chart-5` | `#a78bfa` | Discrete series 5 |
| Charts | `--color-chart-6` | `#fb923c` | Discrete series 6 |

### 3.2 Light / Editorial Companion Layer — Cool Editorial (PDFs, Docs & Future Landing Chrome)

Compact ~9-role editorial layer reusing the same semantic role names as `index.css` (no second token vocabulary). **Not yet applied in `apps/landing/index.html`.** Data-heavy analytical views remain dark-first; Excel workbooks remain governed exclusively by [excel-exports.md](excel-exports.md).

| Role | Hex | Contrast on `#F6F7F9` | Usage |
|---|---|---|---|
| `surface-0` | `#F6F7F9` | — | Page / document canvas |
| `surface-1` | `#ECEFF3` | — | Subtle callouts, table headers |
| `surface-2` | `#E2E7EE` | — | Muted containers, subtle dividers |
| `border-subtle` | `#E2E7EE` | — | Hairline internal separators |
| `border-default` | `#D5DBE3` | — | Standard 1 px editorial borders |
| `border-strong` | `#B8C2CF` | — | Emphasized header / rule lines |
| `text-primary` | `#0D1117` | `17.65:1` (AAA) | Headings, primary prose, light logo neutral bars |
| `text-secondary` | `#4B5563` | `7.05:1` (AAA) | Body copy, subtitles |
| `text-tertiary` | `#5C6675` | `5.42:1` (AA) | Captions, table column headers (`5.04:1` on `#ECEFF3`) |
| `action-primary-active` *(mark)* | `#e0660a` | `3.23:1` (AA ≥ 3:1) | Graphical logo accent & large display highlights on light (`3.46:1` on `#FFFFFF`) |
| `action-muted` *(text)* | `#b54a08` | `4.96:1` (AA ≥ 4.5:1) | Small links, inline accent labels on light (`5.32:1` on `#FFFFFF`) |

## 4. Typography, Numerals & Hairline Illustrations

- **UI & Editorial font:** `Inter` (`apps/desktop-web/public/fonts/Inter-Variable.woff2`), weights `400` / `500` / `600`; body default `13px` in the desktop terminal.
- **Numeric & Technical font:** `JetBrains Mono` (`apps/desktop-web/public/fonts/JetBrainsMono-{Regular,Medium}.woff2`), weights `400` / `500`. Use strictly for financial values, tickers, CVM codes, periods, units, and top-level shell navigation — never as decorative styling.
- **Numeric rules:** `font-variant-numeric: tabular-nums`, right-aligned numeric columns, left-aligned text, explicit scale/currency in column or chart headers, em-dash (`—`) for missing values, source/period/consolidation visible next to the evidence.
- **Hairline figures:** Full-screen empty states may display one decorative architectural Hairline SVG (`apps/desktop-web/src/components/home/BoardFigure.tsx`): plate `#0a0a0a`, strokes `#3a3a3a` / `#707070` / `#4a4a4a`, sole highlight `#ff7a1a`, zero embedded text, honoring `prefers-reduced-motion`.

## 5. Asset Manifest

- **PDF Brand Guide (PT-BR):** `docs/brand/Analytics-Direcao-Visual.pdf`
- **Windows multi-size icon (`16, 24, 32, 48, 64, 128, 256 px`):** `docs/brand/assets/analytics.ico`
- **Master SVGs:**
  - `docs/brand/assets/analytics-mark-dark.svg`
  - `docs/brand/assets/analytics-mark-light.svg`
  - `docs/brand/assets/analytics-mark-mono-black.svg`
  - `docs/brand/assets/analytics-mark-mono-white.svg`
  - `docs/brand/assets/analytics-icon-app.svg`
  - `docs/brand/assets/favicon.svg`
  - `docs/brand/assets/analytics-lockup-horizontal-dark.svg`
  - `docs/brand/assets/analytics-lockup-horizontal-light.svg`
  - `docs/brand/assets/analytics-lockup-stacked-dark.svg`
  - `docs/brand/assets/analytics-lockup-stacked-light.svg`
- **PNG Exports (`docs/brand/assets/png/`):**
  - App icon tiles: `analytics-icon-16.png`, `analytics-icon-24.png`, `analytics-icon-32.png`, `analytics-icon-48.png`, `analytics-icon-64.png`, `analytics-icon-128.png`, `analytics-icon-256.png`, `analytics-icon-512.png`, `analytics-icon-1024.png`
  - Transparent marks: `analytics-mark-dark-256.png`, `analytics-mark-dark-512.png`, `analytics-mark-dark-1024.png`, `analytics-mark-light-256.png`, `analytics-mark-light-512.png`, `analytics-mark-light-1024.png`
  - High-DPI lockups: `analytics-lockup-horizontal-dark-1200w.png`, `analytics-lockup-horizontal-light-1200w.png`, `analytics-lockup-stacked-dark-720w.png`, `analytics-lockup-stacked-light-720w.png`
