import { startLunarApiFixture } from './lunar-api-fixture.mjs';

// Isolated Studio transport tests may inject a chat-store fault double while
// routing and lifecycle still use the single production application.
export function startStudioRunService({ origin, coreUrl, dataDir, port = 0, legacyChat = true }) {
  return startLunarApiFixture({ mode: 'studio', origin, providerUrl: coreUrl, dataDir, port, legacyChat });
}
