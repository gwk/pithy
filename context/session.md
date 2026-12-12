# Pithy

These are instructions for working on the pithy project specifically.

## Python Environment
* Routine recipes use `python3` and tools from the caller's `PATH`. They must not silently select or synchronize a project venv.
* The environment depends on the project and the worktree:
  * If the project justfile defines `develop-global`, then the `main` branch is normally installed as a global editable package.
  * Otherwise `main` is treated like any other worktree and the venv should be activated.
  * If the project does not define a pyproject.toml then there is no venv to activate.
* If the environment exists but a check fails, diagnose missing dependencies and import paths first.
  Do not switch interpreters, recreate the venv or install globally to work around a failure.
* If setup itself fails, for example because the network is blocked, report the failure and stop.
* Agent tool calls may use separate shells.
  A venv that the session did not inherit from the launcher must be activated in each command, or have its `bin` directory supplied first on `PATH` consistently.
  For a prepared uv workspace environment, wrapping the whole operation with `uv run --no-sync just check` is also supported.

## Build Commands
* Check everything: `just check`; runs isort, lint, typecheck, test.
* Lint: `just lint`
* Typecheck: `just typecheck`
* All tests: `just test`
* Unit tests: `just utest`
* Integration tests: `just iotest`
* Test a specific file: `iotest path/to/test` or `python -m utest path/to/test.ut.py`
* Integration tests: `just iotest` or `iotest -fail-fast [path]`
* Format imports: `just isort`
* Format Rust sources: `just fmt-rust`; `just lint` includes clippy via `just lint-rust`.
* Generate code: `just gen`

## Build System
* `just` is used for high-level development commands.
* `make` is used for build steps that have build product dependencies.
* Run `just` and `make help` to list available commands.


## Pithy Contents

The pithy repository contains code for several python packages:
* pithy: general purpose utility library.
* pyrrhus: python utilities backed by rust extensions.
* crafts: miscellaneous build tools.
* iotest: a tool for writing process-based tests that specify text input and output.
* legs: a lexer generator.
* taptools: a collection of command-line tools built on pithy.
* tap_backblaze: Backblaze B2 integration.
* tap_betterstack: Better Stack Telemetry API client and dashboard definitions.
* tap_ops: service deployment to Fedora/systemd servers.
* tolkien: a simple parse token library, factored out as a minimal dependency for other tools.
* utest: a simple unit test system.
* wu: a markdown-like document format and associated tool.

Most of these packages are pure Python.
Pyrrhus is a native extension built with maturin and pyo3.
Because pyrrhus is a member of the uv workspace, a stable Rust toolchain is required to set up any package in this repository.
Rust code targets stable Rust.

The repository also contains `ops/`, a tree of shell scripts for setting up macOS developer machines and Fedora Linux servers.
It is not a python package; see `ops/readme.md`.


## Pithy Project Layout

The pithy project houses multiple Python packages. In order to prevent namespace shadowing in the current working directory,
each package is wrapped in an intermediate directory with an underscore suffix to isolate pyproject.toml files:
```
pithy/ (the git/project root, not the package root)
  pithy_/ (the pithy intermediate)
    pyproject.toml
    pithy (the pithy package root)
  taptools_/
    pyproject.toml
    taptools/ (the taptools package root)
  pyrrhus_/
    pyproject.toml
    Cargo.toml
    pyrrhus/ (the package root, containing both Python and Rust sources)
  ...
```

So for example when we refer to `pithy.web.server`, it is `pithy_/pithy/web/server.py` relative to the project.
If we refer to `.web.server`, we probably mean within the pithy package, or whatever package we are discussing.

A directory can have its own `CTX.md` describing that part of the project, e.g. `legs_/CTX.md`.
Read it before working in that directory if it has not already been loaded into the session.

## Rust

Rust-based packages keep their rust sources in the package directory, interleaved with the python sources,
so that each module's interface and implementation sit together.
Maturin compiles the whole crate into a single `{package}._{package}` extension.
The extension is named after its package rather than something generic like `_core`,
so that it is unambiguous in tracebacks and profiles when several such packages are installed together.

Every native module is three files:
* `M.pyi` declares the interface and is the module's stub
* `M.py` is generated and re-exports the module's functions from the extension, which makes the module importable
* `M.rs` is scaffolded when missing; its implementation bodies are then hand-written and never overwritten.

A crate builds exactly one extension module, so the extension is a single flat namespace: `craft-py-rust-ext` discovers
every `.pyi` in the package and generates the pyo3 wrappers into the one committed `{package}/_{package}.gen.rs`.
The wrappers of a merged interface `n` are exported as `n__f`,
so that interfaces cannot collide; the `.py` re-exports restore the declared names.
To change an interface, edit the `.pyi`, run `just gen-py-rust-exts`, then fill in the `.rs` implementation bodies. Existing `.rs` files receive stdout guidance instead of edits.
Never edit a `.gen.rs` manually. See `pyrrhus_/readme.md` for the layout and its ramifications.


@./common.md
