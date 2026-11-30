#!/usr/bin/env python3
"""Mutation check: break the bring-up firmware in ways the RS3100 RTL punishes
and show that `eac test` on the emulator notices each one.

Works on temporary copies of this project; nothing here is modified.

    python3 firmware/bringup/tools/mutation_check.py            # all mutants
    python3 firmware/bringup/tools/mutation_check.py no_cs      # one

Exit status 0 when every mutant is caught (at least one test fails).
"""
import os
import shutil
import subprocess
import sys
import tempfile

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHIP = os.path.abspath(os.path.join(SRC, "..", "..", "chip.yaml"))

# name: (what it breaks, text to find, replacement)
MUTANTS = {
    "no_clken": ("peripheral clocks never enabled (rs3100_periph.v:65-70)",
                 "    SYSCTRL_CLKEN = SYSCTRL_CLKEN | mask;\n", "    (void)mask;\n"),
    "rxack_after_stop": ("RXACK read after STO, which clears it (i2c_master_bit_ctrl.v:720)",
                         "    int s = i2c_stop();\n    return r != I2C_OK ? r : s;\n}\n\nstatic int eeprom_set_pointer",
                         "    int s = i2c_stop();\n"
                         "    r = (I2C0_SR & I2C0_SR_RXACK_Msk) ? I2C_NACK : (r == I2C_TIMEOUT ? r : I2C_OK);\n"
                         "    return r != I2C_OK ? r : s;\n}\n\nstatic int eeprom_set_pointer"),
    "one_shot_timer": ("CTRL.PERIODIC left 0: the timer stops after one period (rs3100_timer.v:44-45)",
                       "TIMER0_CTRL_PERIODIC_Msk |\n", "\n"),
    "wrong_irq_slot": ("TIMER0 handler in the vector of IRQ5 instead of IRQ0 (rs3100_top.v:52)",
                       "[16 + TIMER0_IRQn] = (void *)TIMER0_IRQHandler,",
                       "[16 + 5] = (void *)TIMER0_IRQHandler,"),
    "no_cs": ("flash CS# (GPIO0[8]) never driven low (board/EVK.md SPI0)",
              "    flash_select(1);\n", ""),
    "no_tip_poll": ("RXR read without waiting for SR.TIP = 0 (i2c_master_top.v:297)",
                    "        if (!(I2C0_SR & I2C0_SR_TIP_Msk)) {\n            *b = (uint8_t)I2C0_RXR;",
                    "        if (1) {\n            *b = (uint8_t)I2C0_RXR;"),
    "no_i2c_enable": ("CTR.EN never set: the core ignores CR (i2c_master_top.v:213)",
                      "I2C0_CTR = I2C0_CTR_EN_Msk;", "I2C0_CTR = 0;"),
    "no_ack_poll": ("EEPROM read back without waiting for the write cycle (board/EVK.md I2C0)",
                    "        if (r != I2C_NACK) {\n            return r;\n        }", "        return I2C_OK;"),
}


def run(name, tmp):
    what, old, new = MUTANTS[name]
    d = os.path.join(tmp, name)
    shutil.copytree(SRC, d, ignore=shutil.ignore_patterns("build", "__pycache__", "evidence"))
    y = os.path.join(d, "eac.yaml")
    with open(y) as f:
        text = f.read().replace("../../chip.yaml", CHIP)
    with open(y, "w") as f:
        f.write(text)
    hit = False
    for fn in ("main.c", "startup.c"):
        p = os.path.join(d, fn)
        with open(p) as f:
            s = f.read()
        if old in s:
            with open(p, "w") as f:
                f.write(s.replace(old, new, 1))
            hit = True
    if not hit:
        print(f"{name}: pattern not found in the firmware; update MUTANTS")
        return False
    b = subprocess.run(["eac", "build", "-p", y], capture_output=True, text=True)
    if b.returncode:
        print(f"{name}: build failed\n{(b.stdout + b.stderr)[-800:]}")
        return False
    t = subprocess.run(["eac", "test", "-p", y], capture_output=True, text=True)
    lines = (t.stdout + t.stderr).splitlines()
    failed = [ln.split(":")[0].replace("FAIL ", "") + "::" + ln.split("::")[1].split(":")[0]
              for ln in lines if ln.startswith("FAIL ")]
    passed = sum(ln.startswith("PASS ") for ln in lines)
    verdict = "CAUGHT" if failed else "MISSED"
    print(f"{verdict} {name}: {what}\n    {len(failed)} failed, {passed} passed"
          + (": " + ", ".join(failed) if failed else ""))
    return bool(failed)


def main():
    names = sys.argv[1:] or list(MUTANTS)
    ok = True
    with tempfile.TemporaryDirectory(prefix="rs3100-mut-") as tmp:
        for n in names:
            ok &= run(n, tmp)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
