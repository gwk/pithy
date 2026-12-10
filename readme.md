# Pithy Repository: Python libraries and utilities

This repository contains the source code for several Python packages:
* `pithy`: a utility library
* `taptools`: command line utilities
* `crafts`: build tools
* `iotest`: an integration test harness
* `legs`: a lexer generator
* `tolkien`: a token datatype
* `utest`: a unit test library
* `wu`: the Writeup markup language

All code is dedicated to the public domain under CC0. Opinions vary, but this approach to licensing arguably creates the least burden for users who copy, modify, and intermix the code. Attribution is nonetheless appreciated!

# Packaging Status

Please note that the packages published to PyPI frequently lag behind the state of this repository. If you are interested in a using a package via PyPI, please get in touch.


# Packaging and Installation

## Quick Start
* Prerequisite: install the approved uv release with `ops/common/install-uv.sh` and add `/opt/uv/bin` to `PATH`; see [the ops instructions](ops/readme.md#install-uv).
* Installation: `just install` for all packages; `sh/install.sh {package} ...` for specific packages. Invokes `uv pip install` against the interpreter selected by `python3`.
* Development (global python): `just develop-global` for all packages; `sh/develop-global.sh {package} ...` for specific packages. Installs editable packages and the root development dependency group at their `uv.lock` versions into the global python (`/opt/py/bin/python3`, or `$GLOBAL_PYTHON` if set).
* Development (workspace venv): `just develop-venv`; invokes `uv sync --all-packages` to install all packages editable into the local `.venv`. Then run the activation command it prints.

For these commands, the justfile invokes the shell scripts with all package names.

Ordinary recipes such as `just check` use `python3` and tools from your `PATH`, without creating or synchronizing an environment.
Use them directly with your global editable installation, or activate your development venv first.
To use a prepared uv workspace environment without activation, run `uv run --no-sync just check`.
`just install` and `just uninstall` both target the interpreter selected by `python3`.
Both development setups install the versions pinned in `uv.lock`. Global setup does not remove installed packages absent from the lock.

## Details

Pithy is a uv virtual workspace. The root `pyproject.toml` lists the package directories as workspace members. A package that depends on another pithy package names it in `[project.dependencies]` and maps it with `{ workspace = true }` in `[tool.uv.sources]`. The root `uv.lock` records the resolved workspace dependencies. When dependency metadata changes, run `just update-uv-lock` and commit the lockfile; `just check` verifies it with `just check-uv-lock`. Do not embed project-mode `uv run` inside individual recipes.

Dependent repositories use pithy as an external uv workspace; see [context/uv-dependent-setup.md](context/uv-dependent-setup.md) and, for deployed apps, [context/uv-deploy.md](context/uv-deploy.md).

Each package's `$PKG_/pyproject.toml` is checked in and edited by hand. A short script, `build/check-pyproject.py`, verifies each one: values shared across packages must match `common.toml`, and `project.scripts` must match the scripts in the package `bin` directory. The check runs as part of `just check` and in the build/develop shell scripts.


# Packages

These packages used to live in separate repositories but got merged together when versioning became too laborious.
More recently, we moved the package source directories into package subdirectories to be more conventional.
As a result the git history is somewhat unusual.

## Pithy

The code in the `pithy` library first started accumulating around 2010 under a different name. It contains a variety of modules, some of which has been used a lot, other parts that are still rather experimental, and some parts that are or should be abandoned.


## Crafts
Crafts is an odd assortment of build tools, most of which are experimental.


## IOTest
`iotest` is a command line program for doing testing other command line programs. It is designed to make it easy to test for expectations in text file outputs. In particular, it allows for parameterizing tests and shows diffs between expected and actual program output. It can also be used as a harness for running collections of unit tests written with the `utest` library (see below).


## Legs
Legs is a lexer generator. It is currently in an experimental state.


## Pithy Tools
`taptools` This is a set of miscellaneous command line tools. They were split out from `pithy` so that the core libary no longer installs command line executables.


## Tolkien
`tolkien` is a very small library that defines a Token type for writing parsers in Python. It was factored out of Legs so that I could use the same structure type independently of the lexer generator.


## UTest
`utest` is a small, standalone library that provides basic unit testing. It can be used in conjunction with `iotest`. More recently it gained a standalone harness option: `python3 -m utest [paths...]` will search the given tests for `*.ut.py` and run those.


## Writeup
A markup language similar to Markdown. This is currently in an experimental state. I have plans to rewrite it but it has been on the back burner for years.
