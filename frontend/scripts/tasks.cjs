const fs = require('fs');
const path = require('path');

const workspaceRoot = path.resolve(__dirname, '..');
const packageRoot = process.cwd();
const taskName = process.argv[2];

const CLEAN_PATHS = [
  'src/components.d.ts',
  'dist',
  'loader',
  'output/react',
  'output/react-cjs',
  'output/vue',
  'output/vue-cjs',
  'www',
];

function resolvePackagePath(relativePath) {
  return path.resolve(packageRoot, relativePath);
}

function assertWorkspaceContext() {
  const isInsideWorkspace =
    packageRoot === workspaceRoot ||
    packageRoot.startsWith(`${workspaceRoot}${path.sep}`);

  if (!isInsideWorkspace || !fs.existsSync(resolvePackagePath('package.json'))) {
    throw new Error(`Run this task from a frontend package directory. Current directory: ${packageRoot}`);
  }
}

function assertInsidePackage(targetPath) {
  if (targetPath !== packageRoot && !targetPath.startsWith(`${packageRoot}${path.sep}`)) {
    throw new Error(`Refusing to operate outside package directory: ${targetPath}`);
  }
}

function removePath(relativePath) {
  const targetPath = resolvePackagePath(relativePath);
  assertInsidePackage(targetPath);
  fs.rmSync(targetPath, { recursive: true, force: true });
}

function clean() {
  CLEAN_PATHS.forEach(removePath);
}

const tasks = {
  clean: {
    description: 'Remove generated Stencil/package build output.',
    run: clean,
  },
};

function printUsage() {
  console.error('Unknown task. Use one of:');
  for (const [name, task] of Object.entries(tasks)) {
    console.error(`  ${name.padEnd(22)} ${task.description}`);
  }
}

const task = tasks[taskName];

if (!task) {
  printUsage();
  process.exit(1);
}

assertWorkspaceContext();
task.run();
