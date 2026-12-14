# PirateMap console redesign

Software: an operational console for people routing requests across model providers.
Primary task: inspect requests, then use the evidence to adjust routing.

## Design decisions

The console uses navy surfaces, a restrained teal action color, and separate
success, warning, and failure colors. Inter carries interface text; JetBrains Mono
carries identifiers and numeric values. Fonts are packaged locally with their
licenses. There are no external font requests or production Node dependencies.

Traffic opens first, with Today (UTC) selected. Request activity sits above trends
and route totals. Its table scrolls independently so a full page of 50 requests
does not bury the charts. Request details open in a keyboard-accessible drawer.
Filters and pagination use hash URLs; credentials never enter those URLs.
Pause live updates freezes presentation, while routing and the event connection
continue. Resume refreshes the current selection.

Models use a searchable table, a comparison tray limited to four models, and
detail sections for overview, pricing, context/capabilities, and benchmarks.
Unknown prices and evidence stay unknown. Subscription costs are distinguished
from metered inference. Dataset refresh and billable model tests remain separate.
Only explicitly compatible benchmark records enter the comparison table.

Configuration uses searchable item lists, common fields, advanced disclosures,
and a persistent draft. Dialogs replace browser prompts. Validation errors are
associated with their fields and summarized by configuration path. Reviews group
changes by configuration section. Revision conflicts retain the draft; the user
can copy its YAML before reloading the saved revision. Restart requirements remain
visible after applying changes.

The voice is direct and factual: name the object, describe the state, label the
action. Charts retain units and timestamps; evidence retains attribution.

## Taste skill adaptation

This redesign applies the design-taste-frontend skill to an authenticated app.
Its shared spacing, typography, neutral surfaces, visible focus, hover/press
feedback, reduced-motion behavior, and browser checks are applicable.
Fullscreen marketing heroes, mandatory decorative scenes, and screen-height
storytelling would obstruct the operational task, so they are not used. Chart
labels and benchmark attribution are functional data, not decorative captions.
These are documented application-specific exceptions, not claims that every
marketing-site checker rule passes.

The skill's motion CSS and JavaScript are copied unchanged under
`piratemap/web`. Hover and press feedback confirms interaction; there are no
scroll reveals, animated telemetry counters, or automatic tab changes.

## Architecture and testing

The browser has one React root, one in-memory authenticated API client, and one
SSE subscription. Traffic, Models, and Configuration are separate modules with
shared UI primitives. Visited screens retain their local state across navigation.
The Python dashboard remains optional on port 3183; authentication and mutation
origin checks are unchanged. Assets are explicitly allowlisted and packaged in
the wheel.

`tests/portal_server.py` provides isolated configuration, credentials, and state.
Set `PORTAL_SEED_TRAFFIC=1` to seed completed, failed, and active traffic. Model
metadata uses cached research without external reads. The optional visual preview
uses the same React components with only the fixture's test key. Its entry point,
routes, and bundle are excluded from the production wheel.

From `portal`, run `npm test`, `npm run build`, and `npx playwright test` against
the fixture server (or set `PORTAL_START_SERVER=1` to start it). For visual review,
build with `PIRATEMAP_PREVIEW=1` and open the fixture server's `/preview` route.
Only the taste skill's foreground browser scripts are used for visual review.

The regression suite covers hash navigation, all rolling time ranges, pagination,
request drawers, focus restoration, SSE reconnect/pause/resume, validation,
revision conflicts, YAML generation, configuration application, responsive
navigation, and reduced motion. Python and package checks cover backend behavior
and distributable assets.

## Verification record

See the [verification report](frontend-verification.md) for exact test results,
performance measurements, taste-gate findings, and application-specific exceptions.
