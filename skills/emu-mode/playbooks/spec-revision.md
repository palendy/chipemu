### Spec revision

**You own the impact analysis.** A new design-document revision, IP update or RTL drop arrived.

1. Snapshot the current spec: `cp chip.yaml /tmp/<chip>-before.yaml` (and the IP files).
2. Diff the sources, not your memory: revision history table, change bars, `git diff` of RTL register files.
3. Update the YAML per the changed sources only. Each changed value cites the new revision.
4. `chipemu diff /tmp/<chip>-before.yaml chip.yaml` — this is the authoritative list of what changed in the model. Every line in it must map to a source change from step 2; a line that does not is a mistake.
5. `chipemu gen`, rebuild every firmware project that uses the chip, run every `chipemu test`. A test that now fails goes through **triage**: the firmware may need the change, or the revision may be wrong.
6. **maintain-chip-skill** for the chip's project skill.
7. Log each change with **show-me-your-work** (revision, register, old, new, source).

**Reply:** the `chipemu diff` output, which firmware breaks because of it (with the failing check), and closed or new assumptions.
