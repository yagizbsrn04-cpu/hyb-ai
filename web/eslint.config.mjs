import a11y from "eslint-plugin-jsx-a11y";
import hooks from "eslint-plugin-react-hooks";
import ts from "typescript-eslint";

export default ts.config(...ts.configs.recommended, a11y.flatConfigs.recommended, {
  plugins: { "react-hooks": hooks },
  rules: { "react-hooks/rules-of-hooks": "error", "react-hooks/exhaustive-deps": "error", "@typescript-eslint/no-unused-expressions": "off",
    "jsx-a11y/label-has-associated-control": ["error", { assert: "either", depth: 3 }] },
});
