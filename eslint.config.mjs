export default [
  {
    files: ["**/*.js", "**/*.mjs", "**/*.cjs", "**/*.jsx"],
    languageOptions: {
      globals: {
        clearTimeout: "readonly",
        document: "readonly",
        getComputedStyle: "readonly",
        GM_addStyle: "readonly",
        location: "readonly",
        MutationObserver: "readonly",
        setTimeout: "readonly",
        window: "readonly",
      },
    },
    rules: {
      "no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
      "no-undef": "error",
      eqeqeq: "error",
      semi: ["error", "always"],
    },
  },
];
