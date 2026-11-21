export function viteFixtureArgs(name) {
  return ['--input-type=module', '--eval', `
    import { createServer } from 'vite';
    const server = await createServer({ cacheDir: ${JSON.stringify('node_modules/.vite-e2e/' + name)} });
    await server.listen();
  `];
}
