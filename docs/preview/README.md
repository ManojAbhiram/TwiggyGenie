# Genie assistant settings

[Open the offline preview](../agent-settings.html) directly in a browser. It runs the React UI with local examples. No API key, provider account, server or network connection is needed. Reloading clears all choices.

Try a provider, select **Use sample key**, choose an ordering model and select **Test model**. A passed check enables **Apply settings**. Select **Simulate quota error** to see how a failed check leaves the active choice unchanged. Switch to Hinglish or a detailed reply to update the sample order.

## Component sources

[AgentSettings.tsx](AgentSettings.tsx) owns the preview state. The components below adapt the public [Aceternity UI](https://ui.aceternity.com/components) registry sources. The registry links identify the starting files for future updates. The build uses the local adaptations, with no runtime downloads.

| React component | Registry source | Adaptation |
|---|---|---|
| Navbar | [Resizable Navbar](https://ui.aceternity.com/registry/resizable-navbar.json) | A compact sticky header retains the preview badge, reset and theme controls. |
| HeroHighlight and Highlight | [Hero Highlight](https://ui.aceternity.com/registry/hero-highlight.json) | The dots track the pointer behind the settings heading. The highlight uses the active theme. |
| BentoGrid and BentoGridItem | [Bento Grid](https://ui.aceternity.com/registry/bento-grid.json) | Form, sample order and activity panels stack on narrow screens. |
| HoverEffect | [Card Hover Effect](https://ui.aceternity.com/registry/card-hover-effect.json) | Keyboard and pointer focus move a shared background. Selecting a provider requires a separate click or key press. |
| Tabs | [Tabs](https://ui.aceternity.com/registry/tabs.json) | Each preference has its own moving selection and pressed buttons. |
| Input, Field and Label | [Input](https://ui.aceternity.com/registry/input.json) and [Label](https://ui.aceternity.com/registry/label.json) | Search and selects share the pointer glow. Native form elements handle focus, labels and keyboard input. |
| StatefulButton and HoverBorderGradient | [Stateful Button](https://ui.aceternity.com/registry/stateful-button.json) and [Hover Border Gradient](https://ui.aceternity.com/registry/hover-border-gradient.json) | The test result determines the icon. A gradient marks the primary action. |
| AnimatedModal | [Animated Modal](https://ui.aceternity.com/registry/animated-modal.json) | A native dialog contains focus. Escape and outside clicks keep the connection. |
| TextGenerateEffect | [Text Generate Effect](https://ui.aceternity.com/registry/text-generate-effect.json) | A short word reveal runs on reply changes. The total and consent question remain stable. |
| BackgroundGradient | [Background Gradient](https://ui.aceternity.com/registry/background-gradient.json) | Two gradient layers frame the illustrated dish. The gradient shifts on hover. |

[Layout components](ui/layout.tsx) and [controls](ui/controls.tsx) import Motion for React. [The theme](preview.css) supplies light and dark colors, responsive sizing and focus styles. Components honor the system preference for reduced motion. The local build uses prefixed Tailwind utilities and embeds the scripts, CSS and license notices in a single HTML file.

## Rebuild and check

From this directory with Node.js and npm installed, run the following commands. The preview was tested with Node.js 22.12 and npm 10.9.

```powershell
npm.cmd ci
npm.cmd run build
npm.cmd test
```

The build type-checks the source and writes [agent-settings.html](../agent-settings.html). The [tests](preview.test.cjs) run the generated page in jsdom. They exercise all six sample providers, model selection, error recovery, disconnect, reset during a test, reply choices, themes and reduced motion. They also check that no requests or stored settings are created. For a visual check, open the file in a browser, navigate by keyboard and verify both layouts and themes.

This directory contains the offline settings preview. The [web client guide](../../frontend/README.md#source-map) maps the production screens and [UI components](../../frontend/README.md#ui-sources) to their React sources. For the Vite build served by FastAPI, follow the [application setup](../../README.md#installation-from-source).
