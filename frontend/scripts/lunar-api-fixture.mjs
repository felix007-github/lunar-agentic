import { execFile, spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdirSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { createInterface } from 'node:readline';
import { createServer } from 'node:net';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

const username = 'browserfixture';
const password = 'Browser fixture password 123!';
const cookieName = 'lunar_session';

export async function freeFixturePort() {
  const listener = createServer();
  await new Promise(resolve => listener.listen(0, '127.0.0.1', resolve));
  const port = listener.address().port;
  await new Promise(resolve => listener.close(resolve));
  return port;
}

export async function stopFixtureProcess(child, { force = false } = {}) {
  if (!child?.pid || child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, 'exit');
  if (process.platform === 'win32') await new Promise(resolve => execFile('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true }, () => resolve()));
  else child.kill(force ? 'SIGKILL' : 'SIGTERM');
  let timer;
  try { await Promise.race([exited, new Promise(resolve => { timer = setTimeout(() => { child.kill('SIGKILL'); resolve(exited); }, 10000); })]); }
  finally { clearTimeout(timer); }
}

export async function startLunarApiFixture({ mode = 'studio', origin, port = 0, dataDir, providerUrl, toolsUrl, legacyChat = false }) {
  const project = new URL('../../services/lunar-api/', import.meta.url);
  const python = fileURLToPath(new URL(process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python', project));
  const directory = dataDir || fileURLToPath(new URL(`../.cache/lunar-api/${randomUUID()}/`, import.meta.url));
  mkdirSync(directory, { recursive: true });
  const args = ['-I', '-B', fileURLToPath(new URL('./fixtures/lunar-api.py', import.meta.url)), '--mode', mode, '--origin', origin, '--data-dir', directory, '--port', String(port)];
  if (providerUrl) args.push('--provider-url', providerUrl);
  if (toolsUrl) args.push('--tools-url', toolsUrl);
  if (legacyChat) args.push('--legacy-chat');
  const child = spawn(python, args, { cwd: fileURLToPath(project), env: { ...process.env, PYTHONUTF8: '1' }, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  let diagnostics = '';
  child.stdout.on('data', chunk => { diagnostics = (diagnostics + chunk).slice(-18000); });
  child.stderr.on('data', chunk => { diagnostics = (diagnostics + chunk).slice(-18000); });
  async function close({ force = false } = {}) {
    await stopFixtureProcess(child, { force });
  }
  async function cleanup() {
    await close({ force: true });
    const result = spawn(python, ['-I', '-B', fileURLToPath(new URL('./fixtures/lunar-api.py', import.meta.url)), '--cleanup', '--data-dir', directory],
      { cwd: fileURLToPath(project), env: { ...process.env, PYTHONUTF8: '1' }, windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] });
    let error = '';
    result.stderr.on('data', value => { error += value; });
    const [code] = await once(result, 'exit');
    if (code !== 0) throw Error('Browser fixture database cleanup failed: ' + error);
  }
  const lines = createInterface({ input: child.stdout }); let timer;
  try {
    const details = await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(Error('Lunar API fixture startup timed out: ' + diagnostics)), 30000);
      lines.once('line', value => { try { resolve(JSON.parse(value)); } catch { reject(Error('Invalid fixture startup: ' + value + '\n' + diagnostics)); } });
      child.once('error', reject); child.once('exit', code => reject(Error(`Lunar API fixture exited (${code}): ${diagnostics}`)));
    });
    const deadline = Date.now() + 30000;
    while (true) {
      try { const response = await fetch(details.url + '/health', { signal: AbortSignal.timeout(1000) }); if (response.ok && (await response.json()).service === 'lunar-api') break; } catch {}
      if (Date.now() > deadline || child.exitCode !== null) throw Error('Lunar API fixture not ready: ' + diagnostics);
      await delay(100);
    }
    const status = await fetch(details.url + '/api/auth/status').then(response => response.json());
    const session = await fetch(details.url + '/api/auth/' + (status.setupRequired ? 'register' : 'login'), {
      method: 'POST', headers: { Origin: origin, 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, password }), signal: AbortSignal.timeout(10000),
    });
    if (!session.ok) throw Error('Browser fixture login failed: ' + session.status + ' ' + await session.text());
    const { user } = await session.json();
    const cookie = session.headers.getSetCookie().find(value => value.startsWith(cookieName + '='))?.split(';', 1)[0];
    if (!cookie) throw Error('Browser fixture login did not issue a session cookie');
    async function authenticatedFetch(path, init = {}) {
      const url = new URL(path, details.url);
      if (url.origin !== details.url) throw Error('Fixture cookies cannot be sent to another origin');
      const headers = new Headers(init.headers);
      headers.set('Cookie', cookie);
      if (!headers.has('Origin')) headers.set('Origin', origin);
      return fetch(url, { ...init, headers });
    }
    async function authenticatePage(page) {
      await page.setCookie({ name: cookieName, value: cookie.slice(cookieName.length + 1),
        url: origin, path: '/', httpOnly: true, sameSite: 'Lax', secure: false });
    }
    return { url: details.url, pid: details.pid, dataDir: directory, schemaPrefix: details.schemaPrefix,
      user, cookie, authenticatePage, fetch: authenticatedFetch, close, cleanup, logs: () => diagnostics };
  } catch (error) { await cleanup(); throw error; }
  finally { clearTimeout(timer); lines.close(); }
}
