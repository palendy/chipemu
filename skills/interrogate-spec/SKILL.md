---
name: interrogate-spec
description: "Adversarial review of a chip or IP spec: several models try to prove values wrong against the design sources, and only findings backed by a quoted source or a firmware probe run survive. Use for /interrogate-spec, contested document readings, or doc-vs-RTL conflicts."
disable-model-invocation: true
---

# Interrogate the spec

Adapted from pstack's interrogate. Report findings; do not apply fixes.

## Frame

Scope: the files the user names, else every chip/IP YAML changed on the branch. State the intent in one line (which chip revision the spec claims to describe).

## Fan out

Spawn one adversary per entry of the `interrogate reviewers` line in `~/.claude/rules/chipemu.md` (default: `fable` high, `opus` high, session model), each as `chipemu:spec-auditor` with this brief:

> Break this spec. For each value you believe is wrong, prove it: quote the source passage or RTL lines that contradict it, or run a probe (a firmware snippet or host test under `chipemu run`/`chipemu test`) whose output shows the emulator diverging from what the source requires. Report each finding with the spec location, the quote or command, its output, and what the source requires. Leave out anything you could not prove. No findings is a valid result.

## Verify

Recheck each finding yourself: reread the quote in its source, rerun the command. Keep findings whose evidence holds. Merge duplicates.

## Output

Intent; verified findings (location, evidence, required value, which adversaries found it); dropped counts per adversary with reasons.
