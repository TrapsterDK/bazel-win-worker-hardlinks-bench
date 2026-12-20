# Windows worker sandbox: hard links vs copies

Throwaway benchmark. Two Bazel binaries build the same Java workspace (80 `java_library` targets)
on `windows-latest` with `--worker_sandboxing --noworker_multiplex` and without symlink support:

- `base`: bazelbuild/bazel#33113, which keeps unchanged input copies in the worker sandbox.
- `link`: `base` plus hard-linked staging of input files and the `DeletePath` read-only fix.

`real/hlbench.py` runs a clean build, an incremental build after an API change and a no-op build
per arm and round, alternating the arm order. `real/summarize.py` prints medians.
