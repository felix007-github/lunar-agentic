// UI-only mocks use a stable account contract. Real API suites log in through
// the production register/login endpoints in lunar-api-fixture.mjs instead.
export const componentFixtureUser = Object.freeze({
  id: '00000000000000000000000000000001', username: 'componentfixture',
  displayName: 'Component fixture', role: 'member', documentPermission: 'edit', active: true,
  createdAt: '2026-12-10T00:00:00Z',
});

export function componentAuthResponse(path, method) {
  if (method === 'GET' && path === '/api/risks/reminders') return { count: 0 };
  if ((method === 'GET' && path === '/api/auth/me') || (method === 'POST' && path === '/api/auth/session/renew')) {
    return { user: componentFixtureUser };
  }
  if (method === 'GET' && path === '/api/auth/status') return { setupRequired: false, registrationEnabled: true };
  return undefined;
}
