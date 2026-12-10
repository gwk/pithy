# Pithy uv Setup for Dependent Repositories

This describes how a dependent repository uses a local pithy checkout through uv.
For deployed apps that pin a pithy revision, see [uv-deploy.md](uv-deploy.md).
For pithy's own development setup, see the [pithy readme](../readme.md#packaging-and-installation).

Install the approved uv release with `ops/common/install-uv.sh` and add `/opt/uv/bin` to `PATH`; see [the ops instructions](../ops/readme.md#install-uv).

Until pithy has versioned releases, dependent repositories use a local pithy checkout as an external uv workspace. Use this layout:

```text
dependent-repo/
  deps/pithy -> local pithy worktree
  pyproject.toml
  uv.lock
```

Use `craft-deps` to select local worktrees before any uv command. Note that even if `crafts` is declared as a developer dependency then it will need to be available prior to running `uv`, because `uv` needs the links to be already set up the first time it is invoked. See `craft-deps -h` for details.

Declare every directly used pithy package by its distribution name. Map each one to the external workspace root:

```toml
[project]
dependencies = [
  'pithy',
]

[dependency-groups]
dev = [
  'utest',
]

[tool.uv.sources]
pithy = { workspace = 'deps/pithy' }
utest = { workspace = 'deps/pithy' }
```

The path is relative to the dependent repository root. Do not list transitive pithy packages unless the repository imports or invokes them directly. After creating the link, run `uv lock` and `uv sync`. Commit `pyproject.toml` and `uv.lock`, but not the link.

## Developer Tools

A developer-only package needs no additional pithy pin. Its setup consists of the ignored `deps/pithy` link, external workspace sources, and the committed lockfile. A typical development recipe creates the link and runs `uv sync`. Checks should include `uv lock --check`.

This arrangement intentionally follows whichever pithy worktree the developer linked. Changing that worktree can change the pithy code without changing `uv.lock`.
