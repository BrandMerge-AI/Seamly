import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    allowedHosts: ['.ts.net'], // tailnet HTTPS via `tailscale serve`, see docs/CHAT.md
    proxy: {
      '/api': { target: 'http://127.0.0.1:8002', rewrite: (p) => p.replace(/^\/api/, '') }, // platform API
      '/gateway': { target: 'http://127.0.0.1:8000', rewrite: (p) => p.replace(/^\/gateway/, '') }, // Studio pipeline
    },
  },
});