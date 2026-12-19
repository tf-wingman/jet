import { toJsxRuntime } from "hast-util-to-jsx-runtime";
import { common, createLowlight } from "lowlight";
import { Fragment, jsx, jsxs } from "react/jsx-runtime";

const grammar = createLowlight(common);
grammar.registerAlias({
  bash: ["zsh", "shell"],
  typescript: ["tsx"],
  ini: ["toml"],
});

export default function Syntax({
  source,
  language,
}: {
  source: string;
  language: string;
}) {
  const name = language.toLowerCase();
  // Keep huge generated files and minified lines out of the regex grammars.
  if (
    !grammar.registered(name) ||
    source.length > 128 * 1024 ||
    source.split("\n").some((line) => line.length > 4096)
  )
    return source;
  return toJsxRuntime(grammar.highlight(name, source), { Fragment, jsx, jsxs });
}
