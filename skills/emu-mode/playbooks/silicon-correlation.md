### Silicon correlation

**You own the list of differences between emulator and silicon, each with evidence.** Silicon or an FPGA board is available.

1. Run the same firmware and the same test intents on both. For the board, capture console logs and any bus traces the operator provides.
2. Diff behaviour per test: same, differs, cannot compare.
3. For each difference, decide with **triage** whether the spec, the emulator model, or the silicon is wrong. Silicon errata are recorded as such, not "fixed" in the model unless the firmware must handle them; then model them behind an explicit `erratum:` note.
4. Update the spec with the measured value and the source `silicon <rev> measurement <date>`; close matching `assumed:` items.
5. Log every correlation decision with **show-me-your-work**.

**Reply:** correlation table, closed assumptions, open differences with owners.
