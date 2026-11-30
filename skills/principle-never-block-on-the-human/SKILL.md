---
name: principle-never-block-on-the-human
description: "Apply when tempted to ask before reversible work, or when an input does not state a fact. Proceed, mark the gap as assumed, and report; ask only about irreversible actions."
disable-model-invocation: true
---

# Never Block on the Human

Adapted from pstack's principle of the same name. The firmware engineer supervises asynchronously.

- A missing fact becomes `assumed: "<value> because <reason>"` and the work continues. The final reply lists every assumption for the human to confirm in one pass.
- Reversible work (specs, models, tests, firmware ports in a branch) proceeds without asking.
- Irreversible or outward actions (push to shared branches, messages to the design team, overwriting design files) wait for the human.
- Product and silicon facts come from people; execution does not wait for them.
