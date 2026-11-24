# markdown-it

- Version: 15.0.3
- Source: https://registry.npmjs.org/markdown-it/-/markdown-it-15.0.3.tgz
- Upstream: https://github.com/markdown-it/markdown-it
- License: MIT; see `markdown-it.LICENSE`.
- Included artifact: `package/dist/browser/markdown-it.esm.min.mjs`.
- Local adjustment: removed the `sourceMappingURL` trailer because the source map is not vendored.
- Package integrity: `sha512-+Az7Ojz3iRGu8KYMvJ6xVhvrxP3eE+vEtJX75Ow88XBpcQNV/0lGX5ZynIIBftREo4DC2jsveAMDaeltmm8QvQ==`.

The dependency is bundled locally by Vite so the application does not require a CDN.
Raw HTML parsing is disabled in `../markdown.mjs`.
