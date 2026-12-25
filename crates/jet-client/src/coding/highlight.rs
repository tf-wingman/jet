//! Semantic colors shared by GTK and the terminal. Parse a fence as one unit so
//! multiline strings, comments and embedded languages retain their context.

use pulldown_cmark::CodeBlockKind;
use std::sync::LazyLock;
use syntect::parsing::{ParseState, Scope, ScopeStack, SyntaxSet};

#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Ink {
    Heading,
    Strong,
    Emphasis,
    Inline,
    Keyword,
    String,
    Function,
    Number,
    Type,
    Property,
    Comment,
    Panel,
    Added,
    Removed,
}

#[derive(Clone, Copy)]
pub struct Palette<T>([T; 14]);

impl<T: Copy> Palette<T> {
    pub fn get(&self, ink: Ink) -> T {
        self.0[ink as usize]
    }
}

impl Palette<u32> {
    pub fn new(theme: &str) -> Self {
        // In Ink order, matching the role definitions in web/src/reply.css.
        Self(match theme {
            "solarized-dark" => [
                0x72c8ff, 0xff9d65, 0xf094c2, 0x61dcc8, 0xf48fc4, 0xc0d451, 0x62c1ff, 0xff9b61,
                0xb2afff, 0x5ad5c8, 0x89a6ab, 0x00242e, 0x93dfa8, 0xff9ca9,
            ],
            "solarized-light" => [
                0x005f96, 0xa2350b, 0x983075, 0x006960, 0x9e306d, 0x526600, 0x005d93, 0xa33814,
                0x4b4ba5, 0x006964, 0x536970, 0xf4ecd8, 0x156346, 0xac2339,
            ],
            "monokai-dark" => [
                0xc7a4ff, 0xffa956, 0xf2de84, 0xb5e85c, 0xff649d, 0xf2e68a, 0xafeb54, 0xc3a1ff,
                0x72deed, 0xffad63, 0xa5a897, 0x1d1e19, 0x93dfa8, 0xff9ca9,
            ],
            "monokai-light" => [
                0x69369b, 0x9b4105, 0x986100, 0x4d6413, 0xa91958, 0x786000, 0x426919, 0x7539a5,
                0x00657c, 0x984309, 0x696658, 0xf2eee2, 0x156346, 0xac2339,
            ],
            "material-dark" => [
                0x9ebeff, 0xffc18c, 0xe1adff, 0x6fe6c3, 0xd89cff, 0x95e5ad, 0x7dcaff, 0xffb574,
                0xff91b7, 0x74dce7, 0x91a2bf, 0x111620, 0x93dfa8, 0xff9ca9,
            ],
            _ => [
                0x2447a6, 0xa1380b, 0x842f95, 0x006655, 0x8238b3, 0x096647, 0x165aba, 0xa33b00,
                0xa41e59, 0x00677c, 0x5a6982, 0xf0f3fb, 0x156346, 0xac2339,
            ],
        })
    }

    pub fn map<T>(self, convert: impl Fn(u32) -> T) -> Palette<T> {
        Palette(self.0.map(convert))
    }
}

pub fn language(kind: CodeBlockKind<'_>) -> String {
    match kind {
        CodeBlockKind::Indented => String::new(),
        CodeBlockKind::Fenced(info) => info
            .split([',', ' ', '\t'])
            .next()
            .unwrap_or_default()
            .to_owned(),
    }
}

static GRAMMARS: LazyLock<SyntaxSet> = LazyLock::new(two_face::syntax::extra_newlines);
static SCOPES: LazyLock<Vec<(Scope, Ink)>> = LazyLock::new(|| {
    use Ink::*;
    [
        ("comment", Comment),
        ("markup.inserted", String),
        ("markup.deleted", Type),
        ("entity.name.function", Function),
        ("support.function", Function),
        ("variable.function", Function),
        ("entity.name", Type),
        ("storage.type", Type),
        ("support.type", Type),
        ("support.class", Type),
        ("entity.tag", Type),
        ("string", String),
        ("constant.character.escape", Keyword),
        ("constant", Number),
        ("keyword", Keyword),
        ("storage", Keyword),
        ("variable", Property),
        ("entity.other.attribute-name", Property),
        ("support.constant", Number),
        ("support", Property),
    ]
    .map(|(prefix, role)| (prefix.parse().expect("valid syntax scope"), role))
    .to_vec()
});

fn ink(stack: &ScopeStack) -> Option<Ink> {
    stack.as_slice().iter().rev().find_map(|scope| {
        SCOPES
            .iter()
            .find(|(prefix, _)| prefix.is_prefix_of(*scope))
            .map(|(_, role)| *role)
    })
}

// The bundled syntax set lacks Prolog. Keep quoted atoms, comments and
// variables distinct from predicates, including across multiline clauses.
fn prolog(source: &str) -> Vec<(Option<Ink>, &str)> {
    static TOKENS: LazyLock<regex::Regex> = LazyLock::new(|| {
        regex::Regex::new(
            r#"(?s)(%[^\n]*|/\*.*?\*/)|('(?:''|\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|([A-Z_][a-zA-Z0-9_]*)|([0-9]+(?:\.[0-9]+)?)|(:-|\?-|-->|\\\+|->|[=<>!;+*/-]|(?-u:\b(?:is|mod|not|true|false|fail)\b))|([a-z][a-zA-Z0-9_]*)"#,
        ).expect("valid Prolog grammar")
    });
    let mut spans = Vec::new();
    let mut offset = 0;
    for capture in TOKENS.captures_iter(source) {
        let value = capture.get(0).unwrap();
        if value.start() > offset {
            spans.push((None, &source[offset..value.start()]));
        }
        let roles = [
            Ink::Comment,
            Ink::String,
            Ink::Property,
            Ink::Number,
            Ink::Keyword,
            Ink::Function,
        ];
        let role = roles
            .into_iter()
            .enumerate()
            .find(|(i, _)| capture.get(i + 1).is_some());
        spans.push((role.map(|(_, role)| role), value.as_str()));
        offset = value.end();
    }
    if offset < source.len() {
        spans.push((None, &source[offset..]));
    }
    spans
}

pub fn highlight<'a>(language: &str, source: &'a str) -> Vec<(Option<Ink>, &'a str)> {
    let plain = || vec![(None, source)];
    if language.is_empty()
        || source.len() > 128 * 1024
        || source.lines().any(|line| line.len() > 4096)
    {
        return plain();
    }
    let name = language.to_ascii_lowercase();
    let token = match name.as_str() {
        "shell" | "bash" | "zsh" => "sh",
        "javascript" => "js",
        "typescript" => "ts",
        "c++" => "cpp",
        "c#" => "cs",
        "patch" => "diff",
        "prolog" | "pro" | "plg" => return prolog(source),
        _ => &name,
    };
    let Some(syntax) = GRAMMARS.find_syntax_by_token(token) else {
        return plain();
    };
    let mut parser = ParseState::new(syntax);
    let mut stack = ScopeStack::new();
    let mut output = Vec::new();
    for line in source.split_inclusive('\n') {
        let Ok(ops) = parser.parse_line(line, &GRAMMARS) else {
            return plain();
        };
        let mut start = 0;
        for (end, op) in ops {
            if end > start {
                output.push((ink(&stack), &line[start..end]));
            }
            if stack.apply(&op).is_err() {
                return plain();
            }
            start = end;
        }
        if start < line.len() {
            output.push((ink(&stack), &line[start..]));
        }
    }
    output
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn highlights_common_fences_without_changing_text() {
        for (language, source) in [
            ("julia", "function f(x)\n x^2\nend"),
            ("r", "x <- c(1, 2)"),
            ("zig", "pub fn main() void {}"),
            ("prolog", "% roots\nroot(X) :- parent(X, 'Ada')."),
            ("rust", "fn main() { /* a\n b */ let n = 42; }"),
            ("ts", "export const name: string = 'Jet';"),
            ("python", "def main():\n    return 42"),
            ("bash", "echo \"$HOME\""),
            ("diff", "-old\n+new\n"),
        ] {
            let spans = highlight(language, source);
            assert_eq!(spans.iter().map(|s| s.1).collect::<String>(), source);
            assert!(spans.iter().any(|s| s.0.is_some()), "{language}: {spans:?}");
            if language == "rust" {
                assert!(
                    spans
                        .iter()
                        .any(|s| s.0 == Some(Ink::Comment) && s.1.contains('b'))
                );
                assert!(spans.contains(&(Some(Ink::Number), "42")));
            }
        }
    }

    #[test]
    fn unknown_and_minified_fences_remain_literal() {
        let source = "let n = 5;".repeat(500);
        assert_eq!(highlight("js", &source), [(None, source.as_str())]);
        assert_eq!(highlight("unknown-language", "<html>"), [(None, "<html>")]);
    }
}
