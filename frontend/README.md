# Twiggy Genie web client

React and TypeScript run in the browser. The production build uses relative paths, local photos, self-hosted fonts and one same-origin session. The Python service serves the app, handles checkout and manages the MCP connection.

## Local use

Install Node.js 22.12 or newer. From this directory, run `npm ci`, then `npm test` and `npm run build`. The tests use Node's experimental TypeScript transformer. The production build type-checks first. The Python application reads `dist/` directly in a source checkout. See the [project README](../README.md) for database and server setup.

For live editing, keep the Python application running at `http://127.0.0.1:8077`, then run `npm run dev`. Vite forwards `/api` requests and preserves the browser's host and origin. Production only needs the built assets. The separate development server is optional.

Use the backend Python environment and its Chromium browser for `python tests/checkout.py --base-url http://127.0.0.1:8077` on an isolated local instance. The browser test creates a test account and verifies a stale typed reply, two distinct high-value approvals across reload and a mobile receipt. Set `CHROME_PATH` when using an existing Chromium executable. Use `npm run format` for Prettier.

## Source map

- `src/main.tsx` owns session and cart state, the chat stream, modal navigation and receipt recovery. Only a non-authorizing operation lookup path is retained in session storage. The theme preference goes into local storage.
- `src/features/Explore.tsx` contains the composer, streamed replies, tool summaries, browse and dish selection. Photos illustrate cuisine styles. Actual dish and restaurant IDs, price, eligibility and ETA come from the API.
- `src/features/Checkout.tsx` shows one current review, explicit edit and approval actions, live tracking and receipts.
- `src/features/Settings.tsx` handles delivery and diet, linked assistants, provider keys, verification, reply preferences and account usage.
- `src/lib/api.ts` wraps HTTP, CSRF, stream framing and shared types. Shared workspace state is typed in `src/lib/context.ts`.

## UI sources

[Aceternity UI](https://ui.aceternity.com/components) adaptations live in [controls.tsx](src/components/ui/controls.tsx) and [layout.tsx](src/components/ui/layout.tsx), derived from the local [settings preview](../docs/preview/README.md). They use Motion, native form semantics, prefixed Tailwind utilities, focus rings, light and dark themes and reduced-motion preferences. They load no remote registry at runtime.

| Surface | Original registry components |
|---|---|
| Navigation and meal composer | [Resizable Navbar](https://ui.aceternity.com/registry/resizable-navbar.json), [Hero Highlight](https://ui.aceternity.com/registry/hero-highlight.json) |
| Restaurant choices and checkout | [Background Gradient](https://ui.aceternity.com/registry/background-gradient.json), [Bento Grid](https://ui.aceternity.com/registry/bento-grid.json) |
| Account and AI settings | [Card Hover Effect](https://ui.aceternity.com/registry/card-hover-effect.json), [Tabs](https://ui.aceternity.com/registry/tabs.json), [Text Generate Effect](https://ui.aceternity.com/registry/text-generate-effect.json) |
| Inputs, actions and modal sheets | [Input](https://ui.aceternity.com/registry/input.json), [Label](https://ui.aceternity.com/registry/label.json), [Stateful Button](https://ui.aceternity.com/registry/stateful-button.json), [Hover Border Gradient](https://ui.aceternity.com/registry/hover-border-gradient.json), [Animated Modal](https://ui.aceternity.com/registry/animated-modal.json) |

DM Sans and Instrument Serif are packaged through Fontsource. Icons are from Lucide React. The food spread uses a custom SVG mask over a local photograph.
