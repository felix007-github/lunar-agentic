import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';
import { defineConfig, globalIgnores } from 'eslint/config';

export default defineConfig([
  // These migrated pages retain their existing TypeScript/unit/browser baseline.
  globalIgnores([
    'dist',
    'src/pages/{SearchPage,FlowsPage,RunsPage,EvaluationsPage}.tsx',
    'src/hooks/useImprovementEligibility.ts',
    'tests/loop/**',
  ]),
  {
    files: ['**/*.{ts,tsx}'],
    extends: [
      js.configs.recommended,
      tseslint.configs.recommended,
      reactHooks.configs.flat.recommended,
      reactRefresh.configs.vite,
    ],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
    rules: {
      'no-debugger': 'error',
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['prosemirror-*'],
              message:
                'Import ProseMirror APIs from @mache-hangar/lunar-editor-core/pm; lunar-editor-core owns the engine dependency.',
            },
          ],
        },
      ],
    },
  },
  {
    // Migrated editor regression fixtures deliberately exercise malformed and
    // partial protocol objects; production editor code keeps the standard rules.
    files: ['**/src/editor/__tests__/**/*.{ts,tsx}'],
    rules: {
      '@typescript-eslint/ban-ts-comment': 'off',
      '@typescript-eslint/no-explicit-any': 'off',
      '@typescript-eslint/no-require-imports': 'off',
    },
  },
]);
