import { execFile, spawn } from 'node:child_process';
import { once } from 'node:events';
import { mkdirSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';

export async function stopFixtureProcess(child, { force = false } = {}) {
  if (!child?.pid || child.exitCode !== null || child.signalCode !== null) return;
  const exited = once(child, 'exit');
  if (process.platform === 'win32') await new Promise(resolve => execFile('taskkill', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true }, () => resolve()));
  else child.kill(force ? 'SIGKILL' : 'SIGTERM');
  let timer;
  try { await Promise.race([exited, new Promise(resolve => { timer = setTimeout(() => { child.kill('SIGKILL'); resolve(exited); }, 10000); })]); }
  finally { clearTimeout(timer); }
}

export async function startLunarApiFixture({ mode = 'studio', origin, port = 0, dataDir, providerUrl, gatewayUrl, toolsUrl, legacyChat = false }) {
  const project = new URL('../../services/lunar-api/', import.meta.url);
  const python = fileURLToPath(new URL(process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python', project));
  const directory = dataDir || fileURLToPath(new URL(`../.cache/lunar-api/${randomUUID()}/`, import.meta.url));
  mkdirSync(directory, { recursive: true });
  const args = ['-I', '-B', fileURLToPath(new URL('./fixtures/lunar-api.py', import.meta.url)), '--mode', mode, '--origin', origin, '--data-dir', directory, '--port', String(port)];
  if (providerUrl) args.push('--provider-url', providerUrl);
  if (gatewayUrl) args.push('--gateway-url', gatewayUrl);
  if (toolsUrl) args.push('--tools-url', toolsUrl);
  if (legacyChat) args.push('--legacy-chat');
  const child = spawn(python, args, { cwd: fileURLToPath(project), env: { ...process.env, PYTHONUTF8: '1' }, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  let diagnostics = '';
  child.stdout.on('data', chunk => { diagnostics = (diagnostics + chunk).slice(-18000); });
  child.stderr.on('data', chunk => { diagnostics = (diagnostics + chunk).slice(-18000); });
  async function close({ force = false } = {}) {
    await stopFixtureProcess(child, { force });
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
    return { url: details.url, pid: details.pid, dataDir: directory, close, logs: () => diagnostics };
  } catch (error) { await close({ force: true }); throw error; }
  finally { clearTimeout(timer); lines.close(); }
}
