import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { loadEnv } from 'vite';
import { VitePWA } from 'vite-plugin-pwa';
import { defineConfig } from 'vitest/config';
import { securityHeaders } from './build/csp.ts';
import { buildEnvGuard } from './build/env.ts';

const proxy = {
  '/api': {
    target: process.env.API_PROXY_TARGET ?? 'http://localhost:8010',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/api/, ''),
  },
};

/** Only built files are cached. There is no runtime rule, so no API answer or PDF is ever stored. */
const pwa = VitePWA({
  registerType: 'prompt',
  injectRegister: false,
  manifest: {
    name: 'CV Optimizer',
    short_name: 'CV Optimizer',
    description: 'Your CV, rewritten for the job you want.',
    start_url: '/',
    display: 'standalone',
    background_color: '#ffd05c',
    theme_color: '#ffd05c',
    icons: [
      { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
      { src: '/icons/maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ],
  },
  workbox: {
    // Switched-off features are not downloaded ahead of time.
    globIgnores: ['**/JobsPage-*'],
    globPatterns: ['**/*.{js,css,html,svg,png}', '**/*-latin-wght-normal*.woff2'],
    navigateFallback: '/index.html',
    navigateFallbackDenylist: [/^\/api\//],
  },
});

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd()), ...process.env };
  return {
    plugins: [buildEnvGuard(env), react(), tailwindcss(), pwa, securityHeaders(env)],
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: { port: 5180, strictPort: true, proxy },
    preview: { port: 4180, strictPort: true, proxy },
    // An inlined font would be a data: URL, which the security policy refuses.
    build: { manifest: true, assetsInlineLimit: (file: string) => (file.endsWith('.woff2') ? false : undefined) },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.test.{ts,tsx}', 'tests/**/*.test.js', 'build/**/*.test.ts'],
      env: {
        VITE_API_URL: 'http://api.test',
        VITE_SUPABASE_URL: 'http://supabase.test',
        VITE_SUPABASE_ANON_KEY: 'test-anon-key',
      },
      css: false,
    },
};
});
