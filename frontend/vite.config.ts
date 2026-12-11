import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import fixture from './fixture.json' with { type: 'json' };

export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    // `npm run fixture` answers /api/plan from fixture.json so the UI runs without the backend.
    mode === 'fixture' && {
      name: 'fixture',
      configureServer(server) {
        server.middlewares.use('/api/plan', (_req, res) => {
          res.setHeader('Content-Type', 'application/json');
          setTimeout(() => res.end(JSON.stringify(fixture)), 400);
        });
      },
    },
  ],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
}));
