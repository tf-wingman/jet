import { toJsxRuntime } from "hast-util-to-jsx-runtime";
import { common, createLowlight } from "lowlight";
import clojure from "highlight.js/lib/languages/clojure";
import dart from "highlight.js/lib/languages/dart";
import dockerfile from "highlight.js/lib/languages/dockerfile";
import elixir from "highlight.js/lib/languages/elixir";
import erlang from "highlight.js/lib/languages/erlang";
import fortran from "highlight.js/lib/languages/fortran";
import fsharp from "highlight.js/lib/languages/fsharp";
import groovy from "highlight.js/lib/languages/groovy";
import haskell from "highlight.js/lib/languages/haskell";
import julia from "highlight.js/lib/languages/julia";
import latex from "highlight.js/lib/languages/latex";
import lisp from "highlight.js/lib/languages/lisp";
import matlab from "highlight.js/lib/languages/matlab";
import nginx from "highlight.js/lib/languages/nginx";
import nix from "highlight.js/lib/languages/nix";
import ocaml from "highlight.js/lib/languages/ocaml";
import powershell from "highlight.js/lib/languages/powershell";
import prolog from "highlight.js/lib/languages/prolog";
import scala from "highlight.js/lib/languages/scala";
import scheme from "highlight.js/lib/languages/scheme";
import vim from "highlight.js/lib/languages/vim";
import zig from "highlightjs-zig";
import { Fragment, jsx, jsxs } from "react/jsx-runtime";

const grammar = createLowlight({
  ...common,
  clojure,
  dart,
  dockerfile,
  elixir,
  erlang,
  fortran,
  fsharp,
  groovy,
  haskell,
  julia,
  latex,
  lisp,
  matlab,
  nginx,
  nix,
  ocaml,
  powershell,
  prolog,
  scala,
  scheme,
  vim,
  zig,
});
grammar.registerAlias({
  julia: ["jl"],
  prolog: ["pro", "plg"],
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
