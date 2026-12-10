# Pithy uv Deployment for Web Apps

This describes how a deployed app pins and installs pithy.
It builds on the development setup in [uv-dependent-setup.md](uv-dependent-setup.md).

A deployed app must separately pin both kinds of input:

* `uv.lock` pins the complete resolved package set and exact third-party versions.
* A committed revision file, such as `pithy.rev`, pins the pithy git commit. A local workspace entry in `uv.lock` records a path, not the checkout's commit.

The development setup remains the same so edits in the linked pithy worktree are editable and visible to reloaders. Before updating the revision file, verify that the selected pithy commit is available from the remote used by the server.

A deployment must perform these steps in order:

1. Check out the app revision.
2. Fetch pithy and check it out at the exact revision recorded by the app.
3. Recreate `deps/pithy` so it points to that checkout.
4. Run `uv sync --locked` with the app's intended deployment groups. Use `--no-editable` when service users cannot read the source checkout or when deployment should run installed artifacts.

`--locked` is essential: the server must fail instead of resolving a different environment. `uv sync` also removes packages outside the selected locked groups, so do not depend on ad hoc installs.

Local workspace packages often retain the same package version while their source changes. A deployment that reuses an environment should therefore force-reinstall each local package. If build isolation is disabled for local packages, include the build backend, currently `flit-core`, in a selected deployment dependency group, let uv install the locked backend first, and pass `--no-build-isolation-package` for each local package. A project may choose to derive these per-package arguments from the editable entries in `uv export --locked` so the list stays aligned with the lockfile.

For a shared system interpreter, also set an explicit `UV_PROJECT_ENVIRONMENT`, prevent uv from downloading Python, compile bytecode during installation, and verify that installed files are readable by service users. These are server layout requirements, not requirements for ordinary virtual environments.
