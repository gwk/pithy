# Maintaining Context

Read this before editing `CTX.md` files or the files they import, writing `_context_keywords_` or `_context_status_` metadata, or adding shared skills.

## Writing CTX.md Files

`CTX.md` files are automatically presented to agents when they interact with a directory and thus serve as natural entry points.
They can import `readme.md` files with `@` syntax to share introductory material and add extra instructions for agents.

## Instruction Files

The following rules apply when editing context instruction files.

* Edit `CTX.md` or its imported sources. Do not edit generated `AGENTS.md` files or replace `CLAUDE.md` symlinks.
* Put instructions shared by Pithy and its dependent projects in Pithy's `context/common.md` or the shared files it imports.

Imports use `@./path.md` syntax. Relative paths resolve from the importing file's directory.
When using `@path` imports, never reference generated `AGENTS.md` files: their retained import paths can resolve relative to the wrong directory, so `craft-context` rejects them.
Do not reference `CLAUDE.md` symlinks either; prefer `CTX.md` instead.
Imports expand recursively, with a maximum of four hops; repeated files are included only once.

Write imports as standalone tokens, preferably on their own lines, without backticks or trailing punctuation.
Enclose literal uses of `@`, including email addresses and import examples, in code spans or fenced code blocks.
Use fenced code blocks in context instruction files; `craft-context` rejects indented code blocks to avoid ambiguous import parsing.
Close all code spans and fences.

After changing instruction sources, run `craft-context instructions` from the project root to regenerate the instructions.
`craft-context all` also refreshes the project's keyword index.
`craft-context validate` checks Python sources and keyword metadata; it does not validate instruction Markdown.

## Module Discovery Metadata

Docstrings and context metadata must be literal syntax; our tools parse them statically and without importing.
Context metadata belongs at module level. For native modules, keep public docs and metadata in `.pyi` interfaces.
`craft-context` queries prefer `.pyi` over paired `.py`; see `craft-context validate -help` for paired documentation warnings.

Include the following in `_context_keywords_`:
* well-known technical terms, including both problem and solution terms;
* significant standard library identifiers for which the module either offers a replacement or a higher-level alternative.

Keywords can be single words or short phrases of up to three words.
Module names match automatically, so keywords need not repeat them.
Keyword lists must contain unique, nonempty strings in Python's sorted order. A status must be a nonblank single-line string.
Run `craft-context validate` to check source metadata without generating files; Pithy's `just check` includes this validation.
`context/index.json` and `context/index.lock` are build products and should be gitignored.

## Shared Skills

When adding or maintaining shared project skills, put them in `context/skills`.
`.agents/skills` and `.claude/skills` are symlinks to that directory.
Keep the directory and both links committed so fresh checkouts do not require sandboxed agents to create them.
