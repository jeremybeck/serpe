import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { VitePWA } from 'vite-plugin-pwa';

// F6 (plan r7): installable PWA. The service worker precaches the app shell only.
// No runtime caching: /api (cross-origin on Render, same-origin via the dev proxy) and
// basemap tiles always go to the network, so a dataset update shows at once and the
// tile providers' own HTTP caching applies (D7). A new deploy waits and prompts
// "New version, reload" (registerType 'prompt'), or takes over on the next launch.
const pwa = VitePWA({
  registerType: 'prompt',
  injectRegister: false, // src/pwa.js registers it in production builds only
  // v1 polish (F6 QA N4): the glob below already precaches the icons, and only woff2 fonts
  // (every target browser supports woff2), so nothing is listed twice.
  manifest: {
    id: '/',
    name: 'Serpe',
    short_name: 'Serpe',
    description: 'Find twisty roads to drive.',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    orientation: 'any',
    theme_color: '#14532D',      // Racing green (--color-serpe-accent)
    background_color: '#FAF9F6', // --color-serpe-surface
    icons: [
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
      { src: '/icons/icon-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ],
  },
  workbox: {
    globPatterns: ['**/*.{js,css,html,svg,png,woff2}'],
    maximumFileSizeToCacheInBytes: 3 * 1024 * 1024, // the lazy browse chunk (map + MapLibre) is ~1.1 MB
    navigateFallback: '/index.html',                 // /road/<id> deep links get the shell
    navigateFallbackDenylist: [/^\/api\//],
    runtimeCaching: [],                              // nothing else is ever cached
    cleanupOutdatedCaches: true,
    clientsClaim: false,
    skipWaiting: false,
  },
  devOptions: { enabled: false },
});

export default defineConfig({
  plugins: [react(), tailwindcss(), pwa],
  server: {
    port: 3000,
    strictPort: true,
    proxy: { '/api': 'http://localhost:5050' },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{js,jsx}'],
    restoreMocks: true,
    unstubEnvs: true,
  },
});
