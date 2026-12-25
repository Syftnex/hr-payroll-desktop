import js from '@eslint/js'
import jsxA11y from 'eslint-plugin-jsx-a11y'
import reactHooks from 'eslint-plugin-react-hooks'
import tseslint from 'typescript-eslint'

export default [
  {
    ignores: [
      '**/dist/**',
      '**/.next/**',
      '**/coverage/**',
      '**/node_modules/**',
      'design-reference/**',
    ],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.ts', '**/*.tsx'],
    plugins: {
      'react-hooks': reactHooks,
      'jsx-a11y': jsxA11y,
    },
    rules: {
      '@typescript-eslint/consistent-type-imports': 'error',
      '@typescript-eslint/no-explicit-any': 'error',
      eqeqeq: ['error', 'always'],
      // react-hooks recommended-latest: rules-of-hooks,
      // exhaustive-deps and the React Compiler lint rules
      // (set-state-in-effect, refs, purity, ...). Data loading goes
      // through useLoad and prop-to-state syncs use the
      // adjust-state-during-render pattern, so this passes clean.
      ...reactHooks.configs['recommended-latest'].rules,
      // jsx-a11y strict set (passes clean).
      ...jsxA11y.flatConfigs.strict.rules,
    },
  },
]
