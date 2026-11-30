"""Human-readable model report: what is modelled, what was guessed."""
from ..roles import MODELS


def generate(chip, emu, rep) -> str:
    c = emu["cpu"]
    L = [f"# {emu['name']} emulator model report", "",
         f"- Core: {c['core']} x{c['count']} ({'Cortex-M' if c['family']=='m' else 'Cortex-A'}), "
         f"{c['clock_hz']/1e6:g} MHz, reset vector 0x{c['reset_vector']:08X}"]
    if c["family"] == "a":
        g = c["gic"]
        L.append(f"- GICv{g['version']}: distributor 0x{g['dist_base']:08X}, CPU interface "
                 f"0x{g['cpu_base']:08X}, {g['num_spi']} SPIs; EL3 {'on' if c['el3'] else 'off'}")
    L += ["", "## Memory", "", "| Name | Kind | Base | Size |", "|---|---|---|---|"]
    for m in emu["memory"]:
        L.append(f"| {m['name']} | {m['kind']} | 0x{m['base']:08X} | {m['size']//1024} KiB |")
    L += ["", "## Peripherals", "", "| Name | Model | Base | IRQ | Registers | Roles bound |",
          "|---|---|---|---|---|---|"]
    for p in emu["peripherals"]:
        L.append(f"| {p['name']} | {p['model']} | 0x{p['base']:08X} | {p.get('irq', '-')} | "
                 f"{len(p.get('regs', [])) or '(built-in model)'} | "
                 f"{', '.join(sorted(p.get('bind', {}))) or '-'} |")
    L += ["", "## Assumptions (guessed, please confirm against the design)", ""]
    if rep.assumptions:
        for a in rep.assumptions:
            L.append(f"- **{a['where']}**: {a['note']}")
    else:
        L.append("- none")
    L += ["", "## Warnings", ""]
    L += [f"- {w}" for w in rep.warnings] or ["- none"]
    L += ["", "## Behaviour models used", ""]
    for m in sorted({p["model"] for p in emu["peripherals"]}):
        L.append(f"- `{m}`: {MODELS[m][2]}")
    L.append("")
    return "\n".join(L)
