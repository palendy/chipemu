---
name: principle-build-the-lever
description: "Apply to any non-trivial or repeated work: extraction, comparison, checks, device models. Build the chipemu command, generator, importer or test that does or proves it, instead of working by hand."
disable-model-invocation: true
---

# Build the Lever

Adapted from pstack's principle of the same name.

- Converting 200 registers from a table by hand is a script (`import-ipxact`, a CSV importer) plus a spot check, not 200 edits.
- "Did anything change?" is `chipemu diff`, not reading two YAML files.
- "Does it still work?" is a host test in `tests/`, not a manual run.
- When delegates fan out, the recipe they follow is a skill or a script they read, not prose repeated in each brief.
- Applying this produces a file: a command, script, or test in the diff. Keep it the smallest tool that does the job.
