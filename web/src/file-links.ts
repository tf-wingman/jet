import type { Element, Root, RootContent, Text } from "hast";

// Restrict bare mentions to familiar filenames. Explicit Markdown links and
// inline paths can also point at extensionless files.
const mention =
  /(?:^|(?<=[\s(["']))((?:[\w@./-]+\/)?[\w.-]+\.(?:mdx?|markdown|html?|css|s[ac]ss|vue|svelte|[cm]?[jt]sx?|jsonc?|yaml|yml|rs|pyi?|jl|r|zig|pl|prolog|go|rb|php|java|kt|swift|c|h|cpp|hpp|cc|cs|dart|lua|sql|toml|xml|sh|bash|txt|lock|ini|conf|exs?|scala|hs|ipynb|proto|graphql|csv|diff|patch)(?::\d+(?::\d+)?|#L\d+)?)(?=$|[\s),.'"\]]|:(?!\d))/gi;

function link(path: string, child: Element | Text): Element {
  return {
    type: "element",
    tagName: "a",
    properties: { href: encodeURI(path) },
    children: [child],
  };
}

export function fileLinks(paths: string[] = []) {
  function walk(parent: Element | Root) {
    parent.children = parent.children.flatMap((node): RootContent[] => {
      if (node.type === "text") {
        const parts = node.value.split(mention);
        return parts.map((value, index) => {
          const text = { type: "text" as const, value };
          return index % 2 ? link(value, text) : text;
        });
      }
      if (node.type !== "element" || ["pre", "a"].includes(node.tagName))
        return [node];
      if (node.tagName === "code") {
        const child = node.children[0];
        if (child?.type === "text" && node.children.length === 1) {
          const value = child.value;
          if (
            paths.includes(value) ||
            /^(?!\/\/)(?:[\w@./-]+\/)?(?:[\w.-]+\.[a-z][\w-]*|Dockerfile|Makefile|LICENSE|README|\.gitignore)(?::\d+(?::\d+)?|#L\d+)?$/i.test(
              value,
            )
          )
            return [link(value, node)];
        }
      } else walk(node);
      return [node];
    }) as typeof parent.children;
  }
  return walk;
}

export function localPath(href: string, directory: string) {
  if (!href || href.startsWith("#") || href.startsWith("//")) return;
  const local = href.replace(/^file:\/\/(?=\/)/, "");
  if (/^[a-z][a-z0-9+.-]*:/i.test(local.replace(/:\d+(:\d+)?$/, ""))) return;
  try {
    const name = decodeURIComponent(local.split(/[?#]/)[0]).replace(
      /:\d+(:\d+)?$/,
      "",
    );
    if (!name || name.endsWith("/")) return;
    if (!directory || name.startsWith("/")) return name;
    const parts = directory.split("/");
    for (const part of name.split("/")) {
      if (part === "..") {
        if (!parts.pop()) return;
      } else if (part && part !== ".") parts.push(part);
    }
    return parts.join("/");
  } catch {
    return;
  }
}
