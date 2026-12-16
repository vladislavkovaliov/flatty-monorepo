import tseslint from "typescript-eslint";
import { nxBoundariesConfig } from "../../eslint.boundaries.config.mjs";

export default [
  {
    ignores: [".next/**", "dist/**", "build/**", "node_modules/**"],
  },
  {
    files: ["src/**/*.{ts,tsx}"],
    languageOptions: {
      parser: tseslint.parser,
      parserOptions: {
        ecmaVersion: "latest",
        sourceType: "module",
        ecmaFeatures: { jsx: true },
      },
    },
    ...nxBoundariesConfig,
  },
];
