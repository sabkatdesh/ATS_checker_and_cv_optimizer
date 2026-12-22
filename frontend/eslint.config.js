import js from '@eslint/js';
import jsxA11y from 'eslint-plugin-jsx-a11y';
import reactHooks from 'eslint-plugin-react-hooks';
import globals from 'globals';
import tseslint from 'typescript-eslint';

const STORAGE_OWNERS = [
  'src/app/theme.ts',
  'src/jobs/activeRun.ts',
  'src/auth/**',
  'src/features/generate/templatePreference.ts',
  'public/theme-init.js',
  '**/*.test.{ts,tsx}',
  'src/test/**',
  'e2e/**',
];

export default tseslint.config(
  // Legacy JavaScript is not linted; each file is linted once it is ported.
  { ignores: ['dist', 'node_modules', 'src/**/*.{js,jsx}', 'tests/**', 'test-results', 'playwright-report'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx,js,mjs}'],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    plugins: { 'react-hooks': reactHooks, 'jsx-a11y': jsxA11y },
    rules: {
      ...reactHooks.configs.recommended.rules,
      ...jsxA11y.configs.recommended.rules,
      'max-lines': ['error', { max: 300 }],
      'no-console': 'error',
      '@typescript-eslint/no-explicit-any': 'error',
      'no-restricted-syntax': [
        'error',
        {
          selector: 'JSXAttribute[name.name="dangerouslySetInnerHTML"]',
          message: 'Render text as text.',
        },
      ],
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: STORAGE_OWNERS,
    rules: {
      'no-restricted-globals': ['error', { name: 'localStorage', message: 'Use the owning storage module.' }],
    },
  },
  { files: ['**/*.tsx'], rules: { 'jsx-a11y/label-has-associated-control': ['error', { depth: 3 }] } },
  { files: ['scripts/**'], rules: { 'no-console': 'off' } },
);
