import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const isLockedMode = mode === 'production' || mode === 'j4';
  const w28AgentBuild = !isLockedMode && mode === 'w28';
  // Watch relay remains disabled throughout Batch II (enabled only in a later authorized batch).
  const w28WatchRelayBuild = false;

  return {
    base: './',
    plugins: [react()],
    define: {
      __W28_AGENT_BUILD__: JSON.stringify(w28AgentBuild),
      __W28_WATCH_RELAY_BUILD__: JSON.stringify(w28WatchRelayBuild),
    },
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
    },
    build: {
      outDir: 'dist',
      emptyOutDir: true,
      sourcemap: true,
    },
  };
});
