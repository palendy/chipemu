---
name: swarm
description: "Fan out N parallel workers over independent slices (one IP block, one document chapter, one firmware test each), drain them, and return one report. Use for /swarm or when a playbook has many independent extraction or verification units."
disable-model-invocation: true
---

# Swarm

Adapted from pstack's swarm. Open a todo list: Frame, Fan out, Aggregate, Report.

## Phase A: Frame

1. State the done predicate per slice (for example "`ip/<block>.yaml` validates, every value cited, `chipemu:spec-auditor` PASS").
2. Partition into slices with no shared output file. IP extraction: one worker per IP file. Never let two workers write `chip.yaml`; the parent writes chip-level facts.
3. Worker model: the `swarm workers` line in `~/.claude/rules/chipemu.md`, else `opus` effort `high`.

## Phase B: Fan out

Spawn all workers in one message as `chipemu:emu-agent`. Each brief stands alone: first line `Read <emu-mode path>/worker.md before anything else.`, then the goal, the slice, input file paths, output path, the done predicate, and the report shape (`PASS`/`ISSUES`/`BLOCKED` with pasted command output).

If a worker drops out, continue with the rest and note it.

## Phase C: Aggregate

Rerun each worker's check yourself (`chipemu validate`, the test it names). A result without pasted output is respawned once, then recorded as a gap. A gap is not a pass.

## Phase D: Report

One table: slice, result, evidence, new assumptions. No raw worker dumps.
