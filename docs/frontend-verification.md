GATE: OPEN 26 (rounds used up)

# Console verification report

The taste gate completed three rounds. It retains 26 findings and four narrowly
scoped navigation waivers. This is **not a claim of GATE: PASS**. The remaining
findings are listed below, alongside the operational-console adaptations.

## Automated behavior and build checks

- Python: **134 passed**, including dashboard assets, optional startup, model
  metadata, context bounds, configuration revisions, and Windows file cleanup.
- Frontend unit tests: **3 passed**, covering reference repair, route ordering,
  and compatible benchmark comparison.
- Browser workflows: **10 passed**, covering navigation, session expiry,
  read-only features, credentials, provider-login cancellation, live reconnects,
  pause/resume, time ranges, request history/drawers, model comparisons, unknown
  and stale evidence, validation/conflicts, YAML, review/apply, retry states,
  keyboard focus restoration, reduced motion, and responsive navigation.
- TypeScript strict build passes, including unused-local/parameter checks.
- Wheel and source distribution build, asset/privacy checks, and `twine check`
  pass. An installed-wheel smoke test outside the source tree verifies CLI
  initialization, configuration validation, authentication, and all ten bundled
  assets, including font signatures.

## Visual and performance checks

The skill's full consistency run covered 1440, 1024, 820, 768, and 390px, plus its
320px narrow-screen walk. It reported 115 FAIL / 277 WARN on the initial build.
Later gate rounds checked the revised 1440/390 layouts and the narrow-screen walk.
The final gate reports 26 open findings and 60 warnings. Its motion-layer finding
was resolved by serving the skill's unchanged CSS/JS directly.

The standalone full-size layout command encountered an undefined `sections`
exception; the gate's layout check subsequently reported the expected missing
marketing `.wrap` container. This standalone checker limitation is recorded,
not reported as a pass. Screenshots from the skill's browser scripts and browser
regressions provide the additional responsive-layout evidence.

Final screenshots were inspected at 1440, 1024, 820, 768, and 390px for Traffic,
and at 1440 and 390px for Models and Configuration. Wide tables and configuration
tabs scroll horizontally on small screens; the fixed draft bar remains available
while the configuration form scrolls beneath it.

Performance: **0 FAIL, 0 WARN**, at both 1440px and 390px. Total transfer was
652.8 KiB, including populated fixture telemetry. Desktop layout shift was 0.035;
mobile was 0.000. The tool reported no broken requests, no unmounted modules,
and two locally loaded font families. These are local CPU-browser measurements,
not production performance guarantees.

Copy lint: **0 FAIL, 1 WARN**. The retained `copy-stat-strip` warning refers to
live request counts, costs, and token totals. Those numbers are the product's
operational data, rather than promotional claims. The preview uses synthetic
fixture traffic; the distributed application reads actual telemetry.

The text colors used by the reported clipped table row have a calculated
contrast of 14.50:1 on its normal panel; muted text is
8.38:1. The screenshot-based contrast finding samples
rows outside their scroll clipping region. Screenshots show readable painted
rows; horizontal scrolling is intentional for wide tables on phones.

## Design adaptations

Kind: software, an authenticated LLM routing console. Palette: PirateMap's navy
surfaces and restrained teal, with semantic status colors. Typography: Inter and
JetBrains Mono. Voice: plain task names, explicit states, and direct actions.

This app retains compact navigation, summary metrics, scrollable data tables,
multiple charts per screen, and a persistent sidebar. It does not use a marketing
hero, decorative scene, or full-screen story sections. The table clipping and
sidebar geometry explain the remaining overlap, cut-text, container, and rhythm
findings. Hash navigation is covered by the four specific waivers below.

No photographs, stand-ins, customer claims, contact details, or assumed product
facts were added. There are no client asset slots or public canonical domain to
supply. The skill motion files remain unchanged. The test preview is separate
from the production entry point and is excluded from the wheel.

The gate fingerprints common root-level frontend directories. This repository
keeps the frontend under `portal/`, so later checks use a preview URL carrying the
actual preview bundle's SHA-256 prefix to identify each rebuilt version. The
preview renders the same components and does not detect or hide from checkers.

## Waivers

1. **links** — `div#portal-root > div.app-shell.portal > aside.sidebar > a.brand "PirateMap"`

   This specific anchor navigates the React hash router. The console browser tests verify Traffic, Models, Configuration, and browser history; it is not an in-page marketing anchor.

2. **links** — `div.app-shell.portal > aside.sidebar > nav > a:nth-of-type(1) "↗ Traffic"`

   This specific anchor navigates the React hash router. The console browser tests verify Traffic, Models, Configuration, and browser history; it is not an in-page marketing anchor.

3. **links** — `div.app-shell.portal > aside.sidebar > nav > a:nth-of-type(2) "◈ Models"`

   This specific anchor navigates the React hash router. The console browser tests verify Traffic, Models, Configuration, and browser history; it is not an in-page marketing anchor.

4. **links** — `div.app-shell.portal > aside.sidebar > nav > a:nth-of-type(3) "⚙ Configuration"`

   This specific anchor navigates the React hash router. The console browser tests verify Traffic, Models, Configuration, and browser history; it is not an in-page marketing anchor.

## Every remaining gate finding

1. **overlap-text** (1440, 390px)

   Target: `div.traffic-page > section.surface.request-surface > div.pagination > span "50 requests on this page"`

   lies over the text "Completed" (td:nth-of-type(1) > span.status.status-completed)

2. **overlap-text** (1440px)

   Target: `section.surface.request-surface > div.pagination > div.button-row > button.btn:nth-of-type(1) "Newest requests"`

   lies over the text "$0.00042" (tr:nth-of-type(8) > td.numeric.mono:nth-of-type(6)) (and 1 more like it: "Tokens 11,600 peak 12-14")

3. **overlap-text** (1440, 390px)

   Target: `section.surface.request-surface > div.pagination > div.button-row > button.btn:nth-of-type(2) "Older requests"`

   lies over the text "Inspect" (td:nth-of-type(7) > button.btn) (and 1 more like it: "Accounting cost $0.02436")

4. **overlap-text** (1440px)

   Target: `div > div.traffic-page > section.trend-grid > article.surface.trend:nth-of-type(1) "Requests 40 peak 12-14 00:00 12-14 07:22"`

   lies over the text "Failed" (td:nth-of-type(1) > span.status.status-failed)

5. **overlap-text** (1440px)

   Target: `main#main-content > div > div.traffic-page > section.surface:nth-of-type(3) "Usage by route Route Connection / model "`

   lies over the text "07:04:34" (td:nth-of-type(1) > time.mono) (and 1 more like it: "Telemetry contains no pr")

6. **no-visual** (1440, 390px)

   Target: `main#main-content > div "Traffic"`

   no picture, effect or mock in this section; a feature section needs a visual

7. **copy-headline** (1440px)

   Target: `div.traffic-page > div.page-intro > div:nth-of-type(1) > h1 "Traffic"`

   "Traffic" does not name what is sold (llm routing console, llm, routing, console, from flags); only the line under it does

8. **copy-headings** (1440px)

   Target: `section.trend-grid > article.surface.trend:nth-of-type(2) > div.section-title > h2 "Tokens"`

   "Tokens" names no product, part, place or section (2 headings like it; at most one brand line per page) (and 1 more like it: "Usage by route")

9. **copy-actions** (1440, 390px)

   Target: `tbody > tr:nth-of-type(1) > td:nth-of-type(7) > button.btn "Inspect"`

   54 actions in the hero ("Filters", "Reset filters", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Inspect", "Newest requests", "Older requests"); at most 2

10. **heading-scale** (1440px)

   Target: `div.traffic-page > div.metrics > div.metric:nth-of-type(1) > strong "58"`

   the figure "58" is set at 26px, larger than the section headings (h2 18px); 2 more like it

11. **contrast** (1440px)

   Target: `table > tbody > tr:nth-of-type(10) > td.numeric.mono:nth-of-type(4) "359,997 ms"`

   body text over a effect reads at 1.3:1 at its worst tenth (needs 4.5:1), on a busy ground

12. **moment-none** (1440px)

   Target: `(the page)`

   a software page (--type) deals no moment: every kind carries one, two on a long page (moments.md)

13. **hero-screen** (1440px)

   Target: `main#main-content > div "TrafficRequests, routing decisions, and "`

   the hero ends at 1882px on a 900px screen, 982px below the fold: it ends at the fold, 1px either way (SR-1)

14. **section-height** (1440px)

   Target: `main#main-content > div "TrafficRequests, routing decisions, and "`

   the section starts at 112px, 112px below the screen grid (0 x 900px): sections start on whole screens (SR-2)

15. **one-section** (1440px)

   Target: `main#main-content > div "TrafficRequests, routing decisions, and "`

   a <div> sits directly in <main>: every part of <main> is a <section> (SR-4)

16. **one-heading** (1440px)

   Target: `section.surface.request-surface > div.section-title > div > h2 "Request activity"`

   the hero holds an h2 (5): its heading is the h1, and an h2 opens the next section (SR-5)

17. **container-edges** (1440px)

   Target: `div#portal-root > div.app-shell.portal > div.app-workspace > header.app-header "MenuPirateMap / TrafficLiveSign out"`

   the nav's content runs 248px from the left and 32px from the right (read from its outermost blocks: no .wrap): 248 and 32px are not one margin; the margin is 64-120px at 1440px (one container, equal margins, 2px either way) (SR-6)

18. **container-edges** (1440px)

   Target: `main#main-content > div "TrafficRequests, routing decisions, and "`

   the content of section 1 runs 248px from the left and 32px from the right (read from its outermost blocks: no .wrap): 248 and 32px are not one margin; the margin is 64-120px at 1440px (one container, equal margins, 2px either way) (SR-6)

19. **container-edges** (1440px)

   Target: `div#portal-root "Skip to contentPirateMap↗Traffic◈Models⚙"`

   a <div> at the top of the page, outside header.nav, main, footer.closing and nav.actionbar (SR-6)

20. **container-edges** (1440px)

   Target: `section.trend-grid > article.surface.trend:nth-of-type(3) > div.section-title > h2 "Accounting cost"`

   the h2 starts 805px right of the container's left: every h1 and h2 starts on it, 2px either way (SR-6)

21. **container-edges** (1440px)

   Target: `section.trend-grid > article.surface.trend:nth-of-type(2) > div.section-title > h2 "Tokens"`

   the h2 starts 413px right of the container's left: every h1 and h2 starts on it, 2px either way (SR-6)

22. **container-edges** (1440px)

   Target: `section.surface.request-surface > div.section-title > div > h2 "Request activity"`

   3 text blocks start on a left line at x 273, 25px from the container's left: text starts on the container's left, or on one split line (x 741, 840, 939) (also "50 requests on this page", "Usage by route") (and 3 more like it: "Request activity", "Usage by route", "Requests") (SR-6)

23. **overlap-text** (390px)

   Target: `div > div.traffic-page > section.trend-grid > article.surface.trend:nth-of-type(3) "Accounting cost $0.02436 peak 12-14 00:0"`

   lies over the text "Completed" (td:nth-of-type(1) > span.status.status-completed)

24. **cut-text** (390px)

   Target: `tbody > tr:nth-of-type(1) > td.model-cell > span.mono "openai/gpt-6-luna"`

   cut 51px at the right by the overflow of main#main-content > div > div.traffic-page > section.surface.request-surface (and 6 more like it: "openai/gpt-6-luna", "openai/gpt-6-luna", "openai/gpt-6-luna", "openai/gpt-6-luna", ...)

25. **cut-text** (390px)

   Target: `table > thead > tr > th.numeric:nth-of-type(3) "Calls"`

   cut 26px at the right by the overflow of main#main-content > div > div.traffic-page > section.surface:nth-of-type(3)

26. **container** (1440, 390px)

   Target: `page`

   no .wrap

## Coverage and reproducibility

The test-only server and preview are documented in
[the design notes](frontend-redesign.md). Browser workflows live in
[console.spec.ts](../portal/e2e/console.spec.ts),
[editor.spec.ts](../portal/e2e/editor.spec.ts), and
[regressions.spec.ts](../portal/e2e/regressions.spec.ts).
The skill screenshots and raw reports remain local under `.taste-skill/`.
They are generated artifacts, not production assets.
