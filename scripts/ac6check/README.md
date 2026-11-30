# ac6check: the Arm Compiler 6 build path without a licence

`armclang` and `armlink` here are stand-ins, not Arm Compiler. They let CI (and anyone
without a licence) check everything in EAC's armclang path that does not depend on Arm's
own tools.

| file | what it is |
|---|---|
| `armclang` | upstream clang with `-D__ARMCC_VERSION=6220000`, so sources take their Arm Compiler branch |
| `armlink` | reads the scatter file (common subset), writes the same layout as a GNU linker script with armlink's `Image$$...`/`Load$$...` symbols, adds a minimal `__main` (copy RW, zero ZI, call `main`) and links with `ld.lld` |

```bash
eac build --toolchain armclang --toolchain-path scripts/ac6check && eac test
scripts/regress.sh ac6        # the three example firmwares, as CI runs them
```

Checked this way: every source compiles in armclang mode; startup code takes the
`__ARMCC_VERSION` branch; every symbol the image needs from the linker exists (an
undefined `__stack_top` in an armclang build fails here as it would in armlink);
the regions fit their sizes; the image boots and passes the tests on QEMU and Renode.

Not checked: armlink's own scatter parser and diagnostics, the Arm C library
(`__main`, `__rt_entry`, semihosting), RW compression. Run
`python scripts/compiler_check.py --toolchain armclang --toolchain-path <bin>` on a
machine with a licensed compiler to close those.

Needs clang and ld.lld (LLVM 14+), and arm-none-eabi-gcc / aarch64-linux-gnu-gcc for libgcc.
