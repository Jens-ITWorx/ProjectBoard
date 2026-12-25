import js from "@eslint/js";
import globals from "globals";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  {ignores: ["dist", "node_modules", "src/api/schema.d.ts", "playwright-report", "test-results"]},
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {files: ["public/sw.js"], languageOptions: {globals: {...globals.serviceworker}}},
  {files: ["public/lang.js"], languageOptions: {globals: {...globals.browser}}},
  {
    files: ["scripts/**/*.mjs", "*.config.{js,ts}", "tests/**/*.{ts,mjs}"],
    languageOptions: {globals: {...globals.node}},
  },
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: {globals: {...globals.browser}},
    plugins: {"react-hooks": reactHooks},
    rules: {
      ...reactHooks.configs.recommended.rules,
      "@typescript-eslint/no-unused-vars": ["error", {argsIgnorePattern: "^_", varsIgnorePattern: "^_"}],
    },
  },
  // Playwright fixtures call their callback `use` and need an empty destructuring; neither is React.
  {files: ["tests/**/*.ts"], rules: {"react-hooks/rules-of-hooks": "off", "no-empty-pattern": "off"}},
);
