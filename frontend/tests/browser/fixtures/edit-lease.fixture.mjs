import assert from 'node:assert/strict';

export function mockedEditLease(request) {
  const pathname = new URL(request.url()).pathname;
  const match = /^\/api\/(html-documents|library\/items)\/([^/]+)\/edit-lease(?:\/(release|events|hold))?$/.exec(pathname);
  if (!match) return null;

  const [, resource, encodedId, action] = match;
  const watching = action === 'events';
  if (request.method() !== (watching ? 'GET' : 'POST')) return null;
  const payload = watching ? null : JSON.parse(request.postData());
  if (payload) assert.match(payload.lease_id, /^[a-f0-9]{32}$/);

  return {
    resource,
    id: decodeURIComponent(encodedId),
    respond(version, displayName) {
      // Non-streaming UI fixtures exercise the lease fallback. The isolated
      // concurrent editing fixture covers the real event stream.
      if (action === 'hold') return request.respond({ status: 404 });
      if (action) return request.respond({ status: 204 });
      const { acquire = true } = payload;
      return request.respond({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ acquired: acquire, editor: acquire ? { displayName } : null, version }),
      });
    },
  };
}
