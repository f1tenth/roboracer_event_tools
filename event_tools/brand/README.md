# The Roboracer brand layer

Roboracer's colours, fonts and logo, defined once for the whole toolkit (docs/design.md,
"The brand layer"). The event site, the bracket and the Event Manager all take them from
here.

**The rule: Nothing else in the toolkit defines a colour or a font.** A stylesheet,
template or script elsewhere refers to the custom properties of `tokens.css`
(`var(--rr-violet)`), links `fonts/fonts.css`, and shows the files of `logo/`. Python code
that needs a value (the site's `theme-color`, for example) asks `brand.token(...)`. A new
colour or font is added here first, with its source.

## What is here

| File | What it is |
|---|---|
| `tokens.css` | The brand as CSS custom properties: paper, ink, text and accent colours, the gradient, hairlines and scrims, font stacks, type scale, spacing, radii, shadows, motion. Properties only: it styles nothing. Under `prefers-reduced-motion` the durations drop to `0s`. |
| `fonts/fonts.css` | `@font-face` rules for the four families, relative addresses, `font-display: swap`, the Latin `unicode-range`. |
| `fonts/space-grotesk-latin.woff2` | Space Grotesk, display (used at 500 and 600). |
| `fonts/manrope-latin.woff2` | Manrope, text (400, 600, 700). |
| `fonts/jetbrains-mono-latin.woff2` | JetBrains Mono, figures and small labels (400, 600). |
| `fonts/red-hat-text-latin.woff2` | Red Hat Text, the labels of the About page (400 to 700), as on the IV 2027 site; token `--rr-font-label`. |
| `fonts/OFL-*.txt` | The licence of each family (SIL Open Font License 1.1), as the project publishes it. |
| `logo/wordmark-on-dark.svg` | The "roboracer" wordmark for ink grounds: letters `#F5F5FA` (text on ink), the "bo" loop in the logo gradient. 151 x 26. |
| `logo/wordmark-on-light.svg` | The same for paper grounds: letters `#0B0C14` (strong text). |
| `logo/stacked-on-dark.svg` | The stacked logo for ink grounds ("robo" over "racer", the "bo" loop in the logo gradient, the line SIMPLE / FAST / OPEN SOURCE), as on the IV 2027 site's hero. 81 x 57. |
| `logo/mark.svg` | The square mark: the gradient tile with "robo racer" cut out. 88 x 88. |
| `logo/favicon.svg` | The square mark without its line of microtext (illegible at icon sizes). |
| `logo/favicon.ico` | The favicon at 16, 32, 48 and 64 px, rendered from `favicon.svg`. |
| `__init__.py` | Helpers, standard library only: the folder paths, `published_files()` and `copy_to(dest)` (what a site copies and the copy itself), `tokens()` and `token(name)`, `font_faces_css(embed=False)`, `embedded_css()` (fonts as `data:` addresses plus tokens, one CSS text with no outside address, for single-file pages such as the exported bracket), `logo_svg(name)`, `logo_data_uri(name)`. |

## How each kind of page gets the tokens and fonts

| Page | How |
|---|---|
| The event site | The builder copies the published files (CSS, fonts, licences, logo) to `assets/brand/` and the favicon to the site root; every page links `assets/brand/fonts/fonts.css` and `assets/brand/tokens.css`. |
| The Results page's bracket block | Carries neither: the site around it provides them. Its `bracket.css` uses only the tokens. |
| The site's `bracket.html` | Links the site's copy (`bracket.render.standalone_page(event, brand_href="assets/brand", home_href="index.html")`). |
| `event-tools bracket export`, and `standalone_page(event)` by default | One self-contained file: `embedded_css()` inlined, the fonts as data addresses, the favicon as a data address. It works offline from disk. |
| The Event Manager | Its server serves the published files from this folder at `/brand/` (and the favicon at `/favicon.ico`), on its own origin; `ui/index.html` links `/brand/fonts/fonts.css` and `/brand/tokens.css`, and `ui/app.css` maps its properties onto the tokens, light and dark. |

## Where every value and file comes from

Fetched on 4 December 2026.

**Colours, gradient, type, shape, shadow, motion:** the custom properties of roboracer.ai's
stylesheet (`https://roboracer.ai/assets/index-6d0yGM58.css`: `--color-rr-*`,
`--color-ink-*`, `--color-paper-*`, `--color-text-*`, `--font-*`, `--text-display-*`,
`--text-lead`, `--text-body`, `--text-small`, `--text-eyebrow`, `--spacing-*`,
`--container-*`, `--radius-*`, `--shadow-*`, `--duration-*`, `--ease-*`), which the tokens
table of docs/design.md copies. They agree everywhere that table gives a value. Names here are
plain: `--color-rr-violet` is `--rr-violet`, `--color-ink-950` is `--rr-ink-950`,
`--color-text-body` is `--rr-text-body`; the type scale is `--rr-size-*`, so
`--text-display-l` is `--rr-size-display-l` with its line height and tracking as
`--rr-leading-display-l` and `--rr-tracking-display-l`, and `--text-body` is
`--rr-size-body`.

**Made here, from what roboracer.ai does rather than a property it names:**

- `--rr-white` (`#ffffff`): the live site's primary button text (`--color-white`).
- `--rr-line` (paper-200) and `--rr-line-strong` (strong text at 40%), `--rr-line-on-ink`
  (text on ink at 10%) and `--rr-line-on-ink-strong` (40%): the live site's hairlines
  (`border-paper-200`, `border-text-on-ink/10`) and its outline button (`.nav-cta`, the
  foreground at 40%).
- `--rr-scrim-strong` (`#07070dd1`, ink at 82%) and `--rr-scrim-soft` (`#07070d40`): the
  stops of the live hero's ink gradient over its video. Text only sits on the strong one,
  which keeps even the muted text on ink above 4.5:1 over a white photo.
- `--rr-measure` (`46rem`): the reading width of prose. The live site sets lead text at
  "max 60ch" and has no named measure.
- `--rr-weight-*`: the weights the brand uses, named.
- For the bracket and the Event Manager (roboracer.ai has no forms, status or dark
  controls): `--rr-violet-light` (`#a78bfa`, violet for text and focus on ink),
  `--rr-race-deep` (`#b45309`, race amber for text on paper), the tints
  `--rr-violet-tint`, `--rr-violet-tint-on-ink`, `--rr-cyan-tint` (selected and
  highlighted grounds), the status colours `--rr-danger`, `--rr-warning`,
  `--rr-success` with their `-tint`, `-on-ink` and `-tint-on-ink` forms (the values the
  Event Manager and the bracket prototype already used), `--rr-line-control` (form control
  outlines, 3:1 on paper), `--rr-backdrop` and `--rr-shadow-overlay` (dialogs), and
  `--rr-font-emoji` (the medals of the standings). Every text and ground pair is tested
  for WCAG AA in tests/brand and tests/manager.

**Fonts:** the Latin subsets Google Fonts serves for the families, unchanged:

- Space Grotesk: `https://fonts.gstatic.com/s/spacegrotesk/v22/V8mDoQDjQSkFtoMM3T6r8E7mPbF4Cw.woff2`
  (byte for byte the file roboracer.ai serves itself as
  `https://roboracer.ai/fonts/space-grotesk-latin-500-600.woff2`)
- Manrope: `https://fonts.gstatic.com/s/manrope/v23/xn7gYHE41ni1AdIRggexSg.woff2`
- JetBrains Mono: `https://fonts.gstatic.com/s/jetbrainsmono/v24/tDbv2o-flEEny0FZhsfKu5WU4zr3E_BX0PnT8RD8yKwBNntkaToggR7BYRbKPxDcwg.woff2`
- Red Hat Text: the Latin subset the IV 2027 race site (`f1tenth/iv2027_race`,
  `custom/assets/red-hat-text-latin.woff2`) ships, with its licence
  `OFL-red-hat-text.txt`; it is not one of roboracer.ai's own fonts.

These are the files the Google Fonts CSS API names for the query roboracer.ai uses
(`family=Manrope:wght@400;600;700&family=JetBrains+Mono:wght@400;600`, plus Space Grotesk
500 and 600). Each is a variable font (one file covers the weights); `fonts.css`
declares the weight range the brand uses.

**Licences** (SIL Open Font License 1.1, no Reserved Font Name), from each project's own
repository:

- `OFL-space-grotesk.txt`: `https://raw.githubusercontent.com/floriankarsten/space-grotesk/master/OFL.txt`
  (line endings changed to LF)
- `OFL-manrope.txt`: `https://raw.githubusercontent.com/googlefonts/manrope/master/OFL.txt`
- `OFL-jetbrains-mono.txt`: `https://raw.githubusercontent.com/JetBrains/JetBrainsMono/master/OFL.txt`

**Logo:**

- The wordmarks: the inline SVG of the navigation logo in roboracer.ai's script bundle
  (`https://roboracer.ai/assets/index-DApJ9JQ4.js`, the component with
  `viewBox="0 0 151 26"`). Its two paths and its gradient (`#00D1DA` to `#FC00FF`) are
  kept as they are; the letters, `currentColor` there, are set to text on ink or strong
  text, and each file names its own gradient.
- `mark.svg`: `https://roboracer.ai/logo-square.svg`, unchanged.
- `favicon.svg`: `mark.svg` without the 28 sub-paths of its microtext line.
- `favicon.ico`: `favicon.svg` rendered at 256 px by headless Chrome and scaled by Pillow.

## Icons

The site's small icons (`site/templates/_icons.html`) are drawn in the text colour, so
they carry no colour of their own. The X, Slack and GitHub marks are the Simple Icons
paths (CC0 1.0); the others are plain strokes drawn for the site.
