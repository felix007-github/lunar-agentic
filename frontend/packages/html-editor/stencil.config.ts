import { Config } from '@stencil/core';
import { sass } from '@stencil/sass';
import { reactOutputTarget } from '@stencil/react-output-target';
import { vueOutputTarget } from '@stencil/vue-output-target';

export const config: Config = {
  namespace: 'lpcp-html-editor',
  srcIndexHtml: 'public/index.html',
  globalStyle: 'src/styles/global.scss',
  minifyJs: false,
  hydratedFlag: { name: "html-editor", selector: "class" },
  plugins: [sass({ includePaths: ['src', 'node_modules'] })],
  outputTargets: [
    reactOutputTarget({
      outDir: 'output/generated/react/generated',
      stencilPackageName: '@lpcp/html-editor',
    }),
    vueOutputTarget({
      componentCorePackage: '@lpcp/html-editor',
      proxiesFile: 'output/generated/vue/generated/components.ts',
      includeImportCustomElements: true,
      customElementsDir: 'dist/components',
      componentModels: [],
    }),
    {
      type: 'dist',
      esmLoaderPath: '../loader',
      copy: [
        { src: '../node_modules/mathlive/fonts', dest: 'fonts' },
      ],
    },
    {
      type: 'dist-custom-elements',
      customElementsExportBehavior: 'auto-define-custom-elements',
      externalRuntime: false,
    },
    {
      type: 'docs-readme',
    },
    {
      type: 'www',
      copy: [
        { src: '../public/index.css', dest: 'index.css' },
        { src: '../public/index.js', dest: 'index.js' },
        { src: '../public/test.html', dest: 'test.html' },
        { src: '../node_modules/mathlive/fonts', dest: 'build/fonts' },
      ],
      serviceWorker: null,
    },
  ],
  devServer: {
    openBrowser: false,
  },
  testing: {
    browserHeadless: 'shell',
  },
};
