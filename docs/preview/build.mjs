// Run npm ci and npm run build from this directory.
import postcss from 'postcss'
import tailwindcss from 'tailwindcss'
import { build } from 'esbuild'
import { readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('.', import.meta.url))
const result = await build({
  absWorkingDir: root,
  entryPoints: ['AgentSettings.tsx'],
  outdir: 'out',
  jsx: 'automatic',
  write: false,
  bundle: true,
  minify: true,
  legalComments: 'none',
  target: 'es2020',
  define: { 'process.env.NODE_ENV': '"production"' },
})
const js = result.outputFiles.find((f) => f.path.endsWith('.js')).text
const { css: utilities } = await postcss([
  tailwindcss({
    content: ['./*.tsx', './ui/*.tsx'],
    prefix: 'tw-',
    corePlugins: { preflight: false },
  }),
]).process('@tailwind utilities;', { from: undefined })
const css = utilities + '\n' + result.outputFiles.find((f) => f.path.endsWith('.css')).text
const notices = {
  react: 'LICENSE',
  'react-dom': 'LICENSE',
  scheduler: 'LICENSE',
  'lucide-react': 'LICENSE',
  motion: 'LICENSE.md',
  'framer-motion': 'LICENSE.md',
  'motion-utils': 'LICENSE.md',
  'motion-dom': 'LICENSE.md',
  tslib: 'LICENSE.txt',
  tailwindcss: 'LICENSE',
}
const licenses = await Promise.all(
  Object.entries(notices).map(
    async ([name, file]) =>
      name +
      '\n' +
      (await readFile(new URL('node_modules/' + name + '/' + file, import.meta.url), 'utf8')),
  ),
)
licenses.unshift('UI components adapted from Aceternity UI (https://ui.aceternity.com/components).')
const html = [
  '<!doctype html><html lang="en"><head><meta charset="utf-8">',
  '<meta name="viewport" content="width=device-width, initial-scale=1">',
  "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; connect-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">",
  '<title>AI assistant settings · Twiggy Genie</title>',
  '<style>' + css + '</style></head><body><div id="root"></div>',
  '<noscript>Enable JavaScript to explore the offline settings preview.</noscript>',
  '<script>' + js.replace(/<\\?\/script/gi, '<\\/script') + '</script>',
  '<!--\n' + licenses.join('\n\n').replaceAll('--', '- -') + '\n--></body></html>',
].join('\n')
await writeFile(new URL('../agent-settings.html', import.meta.url), html)
