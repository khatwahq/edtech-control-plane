import js from "@eslint/js";
import { defineConfig, globalIgnores } from "eslint/config";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import globals from "globals";
import tseslint from "typescript-eslint";

const storageMessage =
  "Browser storage is forbidden: sessions live in an httpOnly cookie (decision 9, SECURITY_AND_PERMISSIONS.md §2).";

export default defineConfig([
  globalIgnores(["dist", "coverage", "node_modules"]),
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2023, globals: globals.browser },
    plugins: { "react-hooks": reactHooks, "react-refresh": reactRefresh },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "error",
      "react-refresh/only-export-components": ["error", { allowConstantExport: true }],
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-restricted-globals": [
        "error",
        { name: "localStorage", message: storageMessage },
        { name: "sessionStorage", message: storageMessage },
        { name: "indexedDB", message: storageMessage },
      ],
      "no-restricted-properties": [
        "error",
        ...["window", "globalThis", "self"].flatMap((object) =>
          ["localStorage", "sessionStorage", "indexedDB"].map((property) => ({ object, property, message: storageMessage })),
        ),
      ],
      "no-restricted-syntax": [
        "error",
        {
          selector: "Literal[value=/^authorization$/i]",
          message: "No Authorization header: the API uses session cookies and CSRF, never bearer tokens.",
        },
        {
          selector: "TemplateElement[value.raw=/Bearer /]",
          message: "No bearer tokens: the API uses session cookies and CSRF.",
        },
        {
          selector: "MemberExpression[property.name='innerHTML']",
          message: "Do not write innerHTML; render through React.",
        },
      ],
    },
  },
]);
