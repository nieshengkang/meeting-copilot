import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const isJ4Mode = mode === 'j4' || process.env.J4_BUILD_ENABLED === 'true';
  const relayRequested = mode === 'w28-relay' || (mode === 'w28' && process.env.W28_WATCH_RELAY_BUILD === 'true');
  const auditRequested =
    mode === 'w29' ||
    process.env.W29_AUDIT_BUILD === 'true';
  const lineageRequested = mode === 'w30' || process.env.W30_LINEAGE_BUILD === 'true';
  if (relayRequested && isJ4Mode) {
    throw new Error('W28_WATCH_RELAY_BUILD is mutually exclusive with J4 build');
  }
  if (auditRequested && isJ4Mode) {
    throw new Error('W29_AUDIT_BUILD is mutually exclusive with J4 build');
  }
  if (lineageRequested && isJ4Mode) {
    throw new Error('W30_LINEAGE_BUILD is mutually exclusive with J4 build');
  }
  const isLockedMode = mode === 'production' || isJ4Mode;
  const w30LineageBuild =
    !isLockedMode &&
    (mode === 'w30' ||
      ((mode === 'w29' || (mode === 'w28' && process.env.W29_AUDIT_BUILD === 'true')) &&
        process.env.W30_LINEAGE_BUILD === 'true'));
  const w29AuditBuild =
    !isLockedMode &&
    (mode === 'w29' || w30LineageBuild || (mode === 'w28' && process.env.W29_AUDIT_BUILD === 'true'));
  const w28WatchRelayBuild = !isLockedMode && relayRequested;
  const w28AgentBuild = !isLockedMode && (mode === 'w28' || w28WatchRelayBuild || w29AuditBuild);

  return {
    base: './',
    plugins: [react()],
    define: {
      __W28_AGENT_BUILD__: JSON.stringify(w28AgentBuild),
      __W28_WATCH_RELAY_BUILD__: JSON.stringify(w28WatchRelayBuild),
      __W29_AUDIT_BUILD__: JSON.stringify(w29AuditBuild),
      __W30_LINEAGE_BUILD__: JSON.stringify(w30LineageBuild),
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
