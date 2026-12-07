// SPDX-License-Identifier: GPL-3.0-or-later
//
// The plugin's pages. The app's own components are imported unedited from
// ../vendor/web/src (copied by tools/sync_from_app.py); the theme fonts and
// agent marks they load come from ../vendor/web/public. The build goes inside
// the Python package, which serves it (src/orbital_plugin/static, git-ignored).
import { createReadStream, readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url))

// The file viewer's PDF engine needs its fonts, CMaps and decoders served
// beside the pages. The plugin that ships them is the app's, in its own
// web/vite.config.ts; it is copied here verbatim between the two marker lines
// (tests/test_vendor.py compares the block with vendor/web/vite.config.ts,
// the app's file at the synced commit). Do not edit inside the markers.
// >>> app web/vite.config.ts: pdfjsAssets
// Spec 090: pdf.js loads CMaps, standard fonts, wasm image decoders and the
// CMYK ICC profile from directory URLs at runtime (the ICC profile and the
// colour-management wasm through a synchronous worker XHR), so they cannot be
// bundled imports. Ship the pinned copies beside the app under
// /pdfjs-<version>/ (never a CDN) and serve the same files in dev.
const PDFJS_DIR = fileURLToPath(new URL('./node_modules/pdfjs-dist/', import.meta.url))
const PDFJS_ASSET_DIRS = ['cmaps', 'standard_fonts', 'wasm', 'iccs']

function pdfjsAssets(): Plugin {
  const { version } = JSON.parse(readFileSync(join(PDFJS_DIR, 'package.json'), 'utf8')) as { version: string }
  const prefix = `pdfjs-${version}`
  // quickjs-eval is pdf.js's embedded-JavaScript engine; previews never run PDF scripts.
  const files = PDFJS_ASSET_DIRS.flatMap((dir) =>
    readdirSync(join(PDFJS_DIR, dir))
      .filter((name) => !name.startsWith('quickjs'))
      .map((name) => `${dir}/${name}`),
  )
  const served = new Set(files)
  return {
    name: 'orbital-pdfjs-assets',
    configureServer(server) {
      server.middlewares.use(`/${prefix}/`, (req, res, next) => {
        let rel: string
        try {
          rel = decodeURIComponent((req.url ?? '').split('?')[0]).replace(/^\/+/, '')
        } catch {
          return next()
        }
        // Exact membership in the listing above: no traversal outside it.
        if (!served.has(rel)) return next()
        if (rel.endsWith('.wasm')) res.setHeader('Content-Type', 'application/wasm')
        else if (rel.endsWith('.js')) res.setHeader('Content-Type', 'text/javascript')
        else res.setHeader('Content-Type', 'application/octet-stream')
        createReadStream(join(PDFJS_DIR, rel)).pipe(res)
      })
    },
    generateBundle() {
      for (const rel of files) {
        this.emitFile({ type: 'asset', fileName: `${prefix}/${rel}`, source: readFileSync(join(PDFJS_DIR, rel)) })
      }
    },
  }
}
// <<< app web/vite.config.ts: pdfjsAssets

// The packages the vendored files import. Those files sit outside web/, where
// no node_modules is found walking up, so each resolves from here (one copy
// of React, and the viewer's previewers).
const VENDORED_PACKAGES = [
  'react', 'react-dom', 'lucide-react',
  'react-markdown', 'remark-gfm', 'dompurify', 'papaparse', 'pdfjs-dist',
  'docx-preview', 'xlsx', '@file-viewer/doc',
]

export default defineConfig({
  plugins: [react(), tailwindcss(), pdfjsAssets()],
  publicDir: here('../vendor/web/public'),
  resolve: {
    // The vendored index.css's `@import "tailwindcss"` resolves from here too.
    alias: [
      { find: '@vendor', replacement: here('../vendor/web/src') },
      { find: /^tailwindcss$/, replacement: here('node_modules/tailwindcss/index.css') },
    ],
    dedupe: VENDORED_PACKAGES,
  },
  // The app's config.ts reads this to know it is served locally.
  define: { 'import.meta.env.VITE_LOCAL_MODE': JSON.stringify('true') },
  build: {
    outDir: here('../src/orbital_plugin/static'),
    emptyOutDir: true,
    // Two pages: the dashboard (index.html) and the launcher's panel
    // (launcher.html, web/src/launcher), which the launcher's window loads.
    rollupOptions: { input: { index: here('index.html'), launcher: here('launcher.html') } },
  },
  server: { fs: { allow: [here('..')] } },
})
