import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react(), tailwindcss()],
    build: {
      rollupOptions: {
        // Charts (Recharts) in their own chunk, so the main bundle stays small and cacheable.
        output: { manualChunks: { charts: ['recharts'] } },
      },
    },
    server: {
      port: 5173,
      strictPort: true,
      // In development the browser calls /api on the Vite server, which forwards to FastAPI.
      proxy: {
        '/api': {
          target: env.VITE_API_PROXY_TARGET || 'http://localhost:8010',
          changeOrigin: true,
        },
      },
    },
  }
})
