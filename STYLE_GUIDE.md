# Styling & Layout Guide

A reference for building a new site with the same visual language and app shell as this project: an earthy green/amber "eco-tech" theme, a fixed collapsible sidebar, floating card-based panels, and soft gradient surfaces. Use this as a system to implement, not a page-by-page spec — apply the same tokens and patterns to whatever pages the new site needs.

## 1. Design Language

- **Mood**: organic, trustworthy, lab/agri-tech. Deep greens paired with a warm amber accent, cream/off-white surfaces, generous rounded corners, soft diffuse shadows (no hard edges or harsh borders).
- **Depth via gradients, not flat color.** Nearly every large surface (body background, sidebar, hero cards, panels) uses a layered `linear-gradient`/`radial-gradient` combination rather than a single flat fill — subtle diagonal color bands and soft corner glows.
- **Motion is subtle and functional**: short easing transitions (~0.16–0.35s) on hover/active/collapse states; small staggered entrance animations for page content (see §7).

## 2. Design Tokens (CSS Custom Properties)

Define everything as CSS variables on `:root` so themes can be swapped at runtime (this app re-themes per customer by rewriting these at runtime via JS).

```css
:root {
  /* Fonts */
  --font-body: "Inter", "Segoe UI", sans-serif;
  --font-display: "Inter Tight", "Inter", "Segoe UI", sans-serif;

  /* Base surfaces */
  --bg: #f2f5ec;
  --surface: #ffffff;
  --surface-soft: #fff7e8;
  --line: #d7e5d4;
  --text: #12351f;
  --muted: #74806d;

  /* Brand / accent (swappable per-tenant) */
  --accent: #236b38;         /* primary brand color */
  --accent-dark: #174d2a;    /* darker shade, used in gradients */
  --accent-deep: #0d301b;
  --accent-bright: #ffb13d;  /* warm amber, used for CTAs/active states */
  --accent-rgb: 35 107 56;
  --accent-dark-rgb: 23 77 42;
  --accent-bright-rgb: 255 177 61;
  --accent-bright-soft: #fff0d2;

  /* Radii */
  --radius-shell: 20px;   /* sidebar / outer shell */
  --radius-panel: 16px;   /* cards, modals */
  --radius-card: 14px;    /* inputs, sub-cards */
  --radius-control: 10px; /* buttons, list rows */
  --radius-pill: 999px;   /* chips, pills, toggles */

  /* Shadows */
  --shadow: 0 14px 36px rgba(18, 53, 31, 0.09);
  --shadow-strong: 0 18px 46px rgba(13, 48, 27, 0.16);
  --shadow-soft: 0 8px 22px rgba(18, 53, 31, 0.07);
}
```

Notes:
- Accent colors are stored twice: as hex (for direct `color`/`background`) and as `R G B` triplets (for `rgb(var(--accent-rgb) / alpha)` usage) so opacity variants don't require separate hardcoded colors.
- Theming works by overwriting `--accent`, `--accent-dark`, `--accent-bright` (and their `-rgb` counterparts) on `document.documentElement` at runtime — keep all color usage referencing these variables, never hardcode the greens/ambers directly in component CSS.

## 3. Typography

- Load a variable-weight sans (Inter) for body text and a tighter display cut (Inter Tight) for headings/UI chrome, plus an optional rounded display face for a logo/wordmark if needed:
  ```css
  @import url("https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=Inter+Tight:wght@600;700;800;900&display=swap");
  ```
- `--font-body` on `body`; `--font-display` on `h1`, `h2`, `h3`, nav items, and buttons.
- Headings are **bold and tight**: `font-weight: 800–900`, `letter-spacing: -0.04em` to `-0.05em`, large fluid sizes via `clamp()`, e.g. hero `h1`: `clamp(2.3rem, 5vw, 4.8rem)` with `line-height: ~0.98`.
- Labels/eyebrows/badges: small caps-style treatment — `font-size: 0.7–0.78rem`, `font-weight: 800–900`, `letter-spacing: 0.1–0.14em`, `text-transform: uppercase`.
- Muted/secondary text uses `--muted`, never a grayscale gray — keep it tinted toward the theme (a desaturated green-gray).

## 4. Page Shell & Sidebar Layout

Overall structure is a fixed sidebar + fluid main content area, not a traditional header/content stack:

```
.app-shell            -> min-height:100vh, padding-left reserves room for sidebar
  .sidebar             -> position: fixed, floating card, inset ~18px from edges
  .workspace           -> main scroll area, width: min(1320px, calc(100vw - 340px))
```

Key behaviors:
- **Sidebar is a floating rounded panel**, not flush to the viewport edge: `position: fixed; inset: 18px auto 18px 18px;` with its own `border-radius` and `box-shadow`, rather than a full-height flush bar.
- **Collapsible**: toggling a class (`.is-collapsed`) on the shell shrinks the sidebar from `260px` to `~62px` and animates `.app-shell`'s `padding-left` and the sidebar's `width`/`padding` together (`transition: width 0.22s ease`). Collapsed sidebar shows icon-only nav, centered.
- Sidebar content stack, top to bottom: brand/logo row (+ collapse toggle) → optional tenant/instance switcher → nav label → nav list (icon + label buttons) → language switcher → user card (name/email/sign-out) pinned to the bottom via `margin-top: auto`.
- Sidebar uses **inverted colors**: dark gradient background (`linear-gradient(180deg, var(--accent), var(--accent-dark))`) with off-white text (`#fffdf7`), distinct from the light workspace.
- **Active nav item** gets a solid amber-accent pill background (`var(--accent-bright)` gradient) with dark text, standing out clearly against the dark sidebar; hover states are a subtle white-alpha overlay.
- **Responsive**: below ~760px the fixed sidebar is replaced by a fixed top bar (logo + hamburger) and the sidebar becomes an off-canvas drawer (fixed, slides from the left, dark backdrop overlay, `z-index` high enough to sit above content). Use a body-scroll-lock (`document.body.style.overflow = "hidden"`) while the drawer is open.

## 5. Core Surfaces

Three recurring "surface" types, all sharing `border: 1px solid rgba(215,229,212,.95)`, a radius token, and a shadow token:

1. **`.panel`** — the workhorse content card. Light, mostly-white background with a very faint diagonal accent-tinted gradient and a soft top-right radial glow. `border-radius: var(--radius-panel)`, `box-shadow: var(--shadow)`.
2. **`.hero-card`** — a bold, dark, brand-colored banner card used at the top of a page for the page's title/intro. Same gradient-accent language as the sidebar (`linear-gradient(135deg, var(--accent), var(--accent-dark))` plus a diagonal light stripe and corner glow), white text, oversized display heading.
3. **Modals** (`.modal-backdrop` + `.modal-card`) — centered, blurred dark backdrop (`backdrop-filter: blur(6px)`, `rgba(13,48,27,.35)`), card uses the panel radius/shadow with a plain cream background.

General page content is laid out as a **CSS grid of these cards** (`.page-grid { display: grid; gap: 0.85rem; }`), not freeform divs — each direct child animates in with a staggered fade/rise on mount (see §7).

## 6. Components

- **Buttons**, three tiers, all `font-family: var(--font-display)`, `font-weight: 800–900`, no default border-radius smaller than `--radius-control`:
  - `.primary-action` — solid amber gradient (`var(--accent-bright)` → lighter amber), dark text, used for the main CTA. Full-width by default; `.inline` modifier for auto-width.
  - `.secondary-action` — outlined/light, `1px solid var(--line)`, off-white background, for secondary actions.
  - `.ghost-action` — no border/background, muted text color, for tertiary/low-emphasis actions (e.g. "sign out").
  - Disabled state: `cursor: progress; opacity: 0.6–0.65` (used generally as the "busy/loading" affordance, not just `disabled`).
- **Inputs**: `min-height: 50px`, `border: 1px solid var(--line)`, `border-radius: var(--radius-card)`, translucent white background (`rgba(255,255,255,.88)`), no visible focus ring beyond browser default unless specified.
- **Chips/pills**: fully-rounded (`border-radius: 999px`), used for tags, status indicators, and filter badges; on dark surfaces they're translucent white, on light surfaces translucent white with a hairline border.
- **Icons**: a single inline `Icon` component rendering hand-picked `<svg>` `<path>` sets by name (stroke-based, `stroke-width: ~2.15`, `stroke-linecap/linejoin: round`, `currentColor`) rather than an icon font/library — keeps icons visually consistent and themeable via `color`.
- **Loading spinner**: a simple bordered circle with one colored edge, `animation: spin 0.75s linear infinite`, sized to match its button context.
- **Drop zones / upload targets**: dashed border in the accent-bright hue, soft radial-gradient background, hover/drag state lifts slightly (`transform: translateY(-2px)`) and intensifies the border.

## 7. Motion

- **Page entrance**: page-level grid fades/rises in on mount — `@keyframes page-enter` (opacity 0→1, small translateY) applied to `.page-grid`, with each direct child getting an additional `surface-enter` animation and a small incremental `animation-delay` (0ms, 35ms, 65ms, 90ms…) so cards cascade in rather than popping simultaneously.
- **Interactive transitions**: hover/active/collapse transitions are short (0.16–0.35s) using `ease` or `cubic-bezier(0.22, 1, 0.36, 1)` for entrances.
- Respect `prefers-reduced-motion: reduce` by disabling/shortening these animations.

## 8. Layout Conventions

- Prefer CSS Grid for page-level layout (`.page-grid`, two-column `*-grid` variants like `.upload-grid`), Flexbox for component-internal alignment (rows of buttons, header bars, chip lists).
- Reusable page-header pattern: a title block on the left, a row of meta chips/actions on the right (`justify-content: space-between`), optional contextual help affordance as a small circular `?`-style trigger that opens an absolutely-positioned popover panel.
- Keep a consistent max content width on the main workspace (`width: min(1320px, calc(100vw - <sidebar gutter>))`) rather than full bleed, so content doesn't stretch unreadably wide on large screens.

## 9. Building a New Site From This

1. Port the token block from §2 into your new project's global stylesheet; swap the accent hex values (and matching `-rgb` triplets) for your new brand colors, keep the shape/shadow tokens as-is or adjust to taste.
2. Import the same (or a similar) font pairing: one workhorse sans for body, one tighter/heavier cut for display/headings.
3. Recreate the app shell: fixed floating sidebar + fluid main area, with a collapse toggle and a mobile off-canvas fallback.
4. Implement `.panel`, `.hero-card`, and modal primitives once, then compose every page from those three surfaces plus buttons/chips/inputs — avoid inventing new one-off card styles per page.
5. Add the staggered entrance animation to your page-content grid for continuity of feel across pages.
