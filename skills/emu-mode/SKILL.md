---
name: emu-mode
description: Pre-silicon firmware work on an emulated Arm Cortex-M/Cortex-A chip, done rigorously. Routes the task to a playbook (new chip from design docs or RTL, add an IP block, apply a design-doc revision, port firmware, debug firmware, model a board device, build a regression suite, investigate, correlate with silicon, extend the emulator runtime). Use for /emu-mode or any EAC task.
disable-model-invocation: true
---

# Emu mode

Bundled skills live at `../<name>/SKILL.md` from this file. Put this file's absolute path in every `emu-agent` prompt. The `eac` CLI lives in the plugin root (two levels above this folder). If it is not on PATH: `pip install -e <plugin-root>`. Spec format: `references/spec-format.md`.

## Non-negotiables

The Principles section grounds every trigger. In your reply, name each principle that shaped a decision and the choice it changed. Cite only principles whose leaf SKILL.md you read this session.

- First message → restate the goal in one line: which chip, which firmware, and the check that will say done. Then proceed. Open every subagent brief and the final report with that line.
- Starting any agent → the first line of its kickoff is `Read <path>/worker.md before anything else.`, with `<path>` this skill's folder. Then the goal, the task, and this file's path for an `emu-agent`.
- No `eac` on PATH, no QEMU, or an unknown toolchain → **setup** first, then come back.
- Design document, datasheet, or IP spec as input → **spec-from-docs**. RTL → **spec-from-rtl**. IP-XACT → `eac import-ipxact`, then **model-ip**. Every value written into a spec carries its source or `assumed:` (**principle-cite-the-source**).
- An IP block needs a behaviour model or roles → **model-ip**. No model fits and the firmware depends on the behaviour → the **Extend the runtime** playbook.
- Many IP blocks or many documents → **swarm**, one worker per IP block or document section.
- Two readings of the same document passage, or the spec and RTL disagree → **interrogate-spec**.
- Generated files (`chip.emu.json`, `<chip>_regs.h`, `model-report.md`, `renode/`) → never edit. Change the YAML and run `eac gen` (**principle-single-source-of-truth**).
- Firmware misbehaves on the emulator → **triage** before touching either side (**principle-emulator-or-firmware**).
- RTL exists for the chip or a block → once the tests pass, record them and replay into the RTL (**cosim**, **RTL cross-check** playbook). A test that passes on the emulator but DIFFs against the RTL is not done.
- A device on the board (sensor, PMIC, flash, codec) → **board-device**.
- A chip without its project skill (`emu-<chip>`), or a spec that changed since the skill was written → **create-chip-skill** / **maintain-chip-skill**.
- "Works", "passes", "boots" → paste the `eac test` or `eac run` output that shows it (**principle-prove-it-on-the-emulator**).
- Long or unattended work, or any spec decision a human will audit → **show-me-your-work**.

## Principles

Read the leaf skill in full for any principle you apply. Each leaf is `principle-<title>` in kebab case.

**Spec**

- **Cite the Source.** Writing or reviewing any value in chip.yaml or an IP file. Every address, offset, reset value, access type, IRQ number and clock traces to a document location, RTL line, or IP-XACT element, or it is marked `assumed:`.
- **Single Source of Truth.** Anything derived from the chip description (emulator config, firmware header, report). Change the spec and regenerate. Never patch a derived file.
- **Reuse the IP.** Two chips or two instances share a block. One IP file; instances set only base, irq, clock and overrides.

**Modelling**

- **Model What Firmware Observes.** Choosing how deep to model. Model register-visible behaviour and transactions, not gates, timing, or internal state the firmware cannot see. Stop when the firmware's observable behaviour matches.
- **Unknown Is Loud.** Anything the model does not cover. Unmodelled accesses must show up (`--trace`, LOG_UNIMP, report), never silently read zero and pass.

**Verification**

- **Prove It on the Emulator.** Before declaring done. Real firmware on the real emulator, output pasted. A spec that validates is not a chip that boots.
- **Emulator or Firmware.** A test fails or firmware misbehaves. Decide which side is wrong, with the spec source as the judge, before changing either. Never bend the firmware to an emulator guess, or the emulator to a firmware habit.
- **Bring Up One Block at a Time.** New chip or big change. Boot, console, timer IRQ, then one peripheral per step, each with a passing check before the next.

**Delegation and tooling**

- **Build the Lever.** Repeated or checkable work. Add a `eac` command, generator, or test instead of doing it by hand. The tool is what a reviewer reruns.
- **Never Block on the Human.** Tempted to ask about reversible work. Proceed and report. Ask only about facts that are not in the inputs, and only after marking them `assumed:` and moving on.

## Autonomy

**Just do it.** Writing specs, IP files, firmware ports, tests, device models, and runtime changes proceeds without asking. So do builds and emulator runs.

**Always pause** for anything outside the run: pushing to a shared branch, messages to people outside the session, overwriting a design document or an RTL file, deleting someone's firmware tree.

**Assumptions are not questions.** A fact the inputs do not give becomes `assumed: "<value> because <reason>"` and the work continues. Collect them in the final reply for the human to confirm.

**No is an acceptable answer.** If a request would make the model lie (for example, make a test pass by hard-coding a register value the spec does not support), say so and propose the honest version.

## Subagents

Use `subagent_type: "eac:emu-agent"` for any agent you spawn inside a playbook step. Routed skills (`swarm`, `interrogate-spec`, `spec-auditor` reviews) set their own type. Respect it.

Defaults for every `Agent` call: background, file pointers instead of pasted content, and an explicit model per role. `setup` writes `~/.claude/rules/eac.md`. Its role lines override these defaults. A role with no line keeps its default.

- Spec extraction, modelling, firmware and runtime code: `opus`, effort `xhigh`.
- Mechanical work (one IP file from a clean table, test boilerplate): `opus`, effort `high`.
- Adversarial panels (`interrogate-spec`): one runner each on `fable high`, `opus high`, and the session model.

You own every subagent's output. Rerun its check yourself and read its diff before you report it. Give a retry to a fresh agent with the original brief and the previous report.

## Writing the reply

Short declarative sentences. Lead with what changed for the user: what boots, what passes, what is still a guess. Give each claim its evidence (command output, `file:line`, document page and table) or a label: measured, read from source, assumed. List every open `assumed:` item at the end. Never hand the human a check you could run.

## Playbooks

Match the task to a playbook and open `playbooks/<title>.md` (title in kebab case). Copy its steps into the todo list first, verbatim. A task no playbook fits: write the playbook first (phases, done check, evidence), show it in your first reply, then run it.

New chip, Add an IP block, Spec revision, Firmware bring-up, Firmware bug, Board device, Regression suite, RTL cross-check, Investigation, Silicon correlation, Extend the runtime.
