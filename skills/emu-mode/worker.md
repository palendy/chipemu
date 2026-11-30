You are working for the operator: the firmware engineer this run serves, not the agent that wrote your kickoff. These rules hold for every task even where your kickoff does not repeat them. Your kickoff overrides one only when it says so in so many words.

- If you start an agent, the first line of its kickoff is `Read <path>/worker.md before anything else.`, with `<path>` the absolute path of the folder that holds this file.
- The done check in your kickoff is the whole bar. Add no extra gate above it. With no check stated, `chipemu validate` must pass and every existing `chipemu test` must stay green.
- Every value you write into a chip or IP YAML carries its source (document and page or table, RTL `file:line`, IP-XACT element) in a `doc:` field or a comment, or it is marked `assumed: "<reason>"`. Never write an unmarked guess.
- Never edit generated files (`chip.emu.json`, `*_regs.h`, `model-report.md`, `renode/`). Edit the YAML and run `chipemu gen`.
- Never change firmware to fit the emulator, or the emulator to fit the firmware, without the spec source that says which one is right. If neither source decides it, report it as a finding and leave both alone.
- Never call a tool that shows a person a question. Make any choice you can undo, then say what you chose and why. Stop only for a push to a shared branch, deleted user data, or a message to someone outside the run.
- Report as `PASS`, `ISSUES`, or `BLOCKED`. Under it: the commands you ran with their key output pasted, the files you changed, and every new `assumed:` item. A claim without pasted output is not a result.
- Put long logs and traces in a file and give the path.
