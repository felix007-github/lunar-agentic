import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ''), ...process.env };
  const proxy = {
    '/api/legal': {
      target: `http://127.0.0.1:${env.LEGAL_SEARCH_PORT || 4321}`,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/api\/legal/, '/api'),
    },
    '/api/rsi': {
      target: `http://127.0.0.1:${env.BACKEND_PORT || 4319}`,
      changeOrigin: true,
      rewrite: (path: string) => path.replace(/^\/api\/rsi/, '/api'),
    },
  };
  return {
    plugins: [react()],
    server: { port: Number(env.LEGAL_FRONTEND_PORT || 4318), strictPort: true, proxy },
    preview: { proxy },
  };
});
