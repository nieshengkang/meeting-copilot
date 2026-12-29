import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const isJ4Mode = mode === 'j4' || process.env.J4_BUILD_ENABLED === 'true';
  const relayRequested = mode === 'w28-relay' || (mode === 'w28' && process.env.W28_WATCH_RELAY_BUILD === 'true');
  if (relayRequested && isJ4Mode) {
    throw new Error('W28_WATCH_RELAY_BUILD is mutually exclusive with J4 build');
  }
  const isLockedMode = mode === 'production' || isJ4Mode;
  const w28WatchRelayBuild = !isLockedMode && relayRequested;
  const w28AgentBuild = !isLockedMode && (mode === 'w28' || w28WatchRelayBuild);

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
