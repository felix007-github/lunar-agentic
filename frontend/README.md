# Frontend Workspace

The frontend is a pnpm/Turborepo workspace containing the Redline review
application and its reusable web-component packages.

## Packages

```text
frontend/
|-- app/                       React review application
`-- packages/
    `-- html-editor/           CodeMirror/ProseMirror HTML editor components
```

The application consumes `@lpcp/html-editor` through a workspace dependency and
`@mache-hangar/components` from npm. The generated React wrappers for
`@lpcp/html-editor` load compiled Stencil custom elements from
`packages/html-editor/dist`, so editor development requires the Stencil watch
task to remain active.

## Requirements

- Node.js 20 or newer.
- pnpm 11.1.3 (the workspace-pinned package manager).
- Redline backend running at `http://127.0.0.1:8000` for API-backed pages.

## Development

Install dependencies once:

```bash
pnpm install
```

Start all workspace development tasks:

```bash
pnpm dev
```

For focused editor/application work, run these in separate terminals:

```bash
pnpm dev:html-editor
pnpm dev:app
```

The application is served at `http://localhost:5000`.

`pnpm dev:app` by itself starts only Vite. It does not watch html-editor source
changes, and the application may continue using stale files under
`packages/html-editor/dist`.

## Common Commands

```bash
pnpm build
pnpm typecheck
pnpm test
pnpm lint
pnpm clean
```

Package-scoped commands are also available:

```bash
pnpm dev:html-editor
pnpm dev:app
pnpm build:html-editor
pnpm build:app
```

## Documentation

- [Review application](app/README.md)
- [HTML editor package](packages/html-editor/README.md)
- [Orchestrator: Python chat, editing and retrieval service](../services/orchestrator/README.md)
- [Core: review cases, files and chat persistence](../services/core-service/README.md)
