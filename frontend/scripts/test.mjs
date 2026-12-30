import { spawn } from 'node:child_process';
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

const root = fileURLToPath(new URL('..', import.meta.url));
const files = (directory, suffix) => readdirSync(resolve(root, directory), { withFileTypes: true })
  .filter(entry => entry.isFile() && entry.name.endsWith(suffix))
  .map(entry => `${directory}/${entry.name}`).sort();
const unit = (name, directory, sharedProcess = false) => ({
  name, group: name,
  // Keep file isolation while limiting the Vite instances used by application tests.
  commands: [['--test', ...(sharedProcess ? ['--experimental-test-isolation=none'] : ['--test-concurrency=1']), ...files(directory, '.test.mjs')]],
});
const browser = (name, group, script, ...args) => ({ name, group, commands: [[script, ...args]] });
const discoverBrowser = group => files('tests/browser/' + group, '.browser.mjs').map(script =>
  browser(`${group}-${script.split('/').at(-1).replace('.browser.mjs', '')}`, group, script));

const suites = {
  unit: [unit('studio', 'tests'), unit('search', 'tests/search', true)],
  editor: [{ name: 'editor', group: 'editor', commands: [[
    '--experimental-vm-modules', 'node_modules/jest/bin/jest.js',
    '--config', 'jest.editor.config.cjs', '--runInBand',
  ]] }],
  browser: [
    browser('app-navigation', 'navigation', 'tests/browser/app-navigation-e2e.mjs'),
    browser('data-bank', 'navigation', 'tests/browser/library-e2e.mjs'),
    browser('risk-dashboard', 'navigation', 'tests/browser/risk-dashboard-e2e.mjs'),
    browser('risk-devices', 'navigation', 'tests/browser/risk-devices-e2e.mjs'),
    { name: 'studio-tables', group: 'studio', commands: [
      ['tests/browser/table-editor-e2e.mjs', '--cell-hit-only'], ['tests/browser/table-editor-e2e.mjs'],
    ] },
    browser('studio-ai', 'studio', 'tests/browser/ai-editor-e2e.mjs'),
    browser('studio-sse', 'studio', 'tests/browser/ai-chat-sse-e2e.mjs'),
    browser('studio-navigation', 'studio', 'tests/browser/ai-chat-node-navigation-e2e.mjs'),
    browser('studio-runs', 'studio', 'tests/browser/studio-runs-e2e.mjs'),
    browser('studio-persistence', 'studio', 'tests/browser/document-persistence-e2e.mjs'),
    browser('studio-edit-lease', 'studio', 'tests/browser/document-edit-lease-e2e.mjs'),
    ...discoverBrowser('search'),
    browser('citations', 'citations', 'tests/browser/citations-e2e.mjs'),
  ],
};

function help() {
  console.log(`前端测试入口（在 frontend 目录运行，从仓库根目录请使用 pnpm --dir frontend）：
  pnpm test                            应用单测 + 编辑器集成测试
  pnpm test:unit [studio|search]         应用单测，可选择一个或多个模块
  pnpm test editor [Jest 参数]           编辑器集成测试
  pnpm test:browser [模块或用例]         浏览器回归
  加 --list 只列出选中的测试，不启动测试进程

浏览器模块：studio、search、citations、navigation
单个用例名称见 pnpm test:browser --list`);
}

async function main() {
  const args = process.argv.slice(2).filter(arg => arg !== '--');
  if (args.includes('--help') || args.includes('-h')) { help(); return; }
  const listOnly = args.includes('--list');
  const [mode = 'default', ...selectors] = args.filter(arg => arg !== '--list');
  const modes = mode === 'default' ? ['unit', 'editor'] : [mode];
  if (modes.some(value => !Object.hasOwn(suites, value))) throw Error(`未知测试类型：${mode}。运行 pnpm test --help 查看用法。`);
  if (mode === 'default' && selectors.length) throw Error('默认测试入口不接受模块参数。');
  const selected = modes.flatMap(kind => {
    if (kind === 'editor') return suites.editor.map(suite => ({ ...suite, kind, commands: suite.commands.map(command => [...command, ...selectors]) }));
    for (const selector of selectors) {
      if (!suites[kind].some(suite => suite.name === selector || suite.group === selector)) {
        throw Error(`未知 ${kind} 测试：${selector}。可选：${suites[kind].map(suite => suite.name).join('、')}`);
      }
    }
    return suites[kind].filter(suite => !selectors.length || selectors.includes(suite.name) || selectors.includes(suite.group))
      .map(suite => ({ ...suite, kind }));
  });
  for (const suite of selected) {
    console.log(`\n[${suite.kind}/${suite.name}]`);
    for (const command of suite.commands) {
      if (listOnly) {
        console.log('  node ' + command.map(arg => /\s/.test(arg) ? JSON.stringify(arg) : arg).join(' '));
        continue;
      }
      const code = await new Promise((resolveExit, reject) => {
        const child = spawn(process.execPath, command, { cwd: root, stdio: 'inherit', windowsHide: true });
        child.once('error', reject);
        child.once('close', exitCode => resolveExit(exitCode ?? 1));
      });
      if (code !== 0) { process.exitCode = code; return; }
    }
  }
}

await main().catch(error => { console.error(error.message); process.exitCode = 1; });
