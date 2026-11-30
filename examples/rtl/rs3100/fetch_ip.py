#!/usr/bin/env python3
"""Fetch the third-party IP RTL that RS3100 integrates, at pinned commits.

The IP is OpenCores code under its own licences (uart16550 and gpio: LGPL,
i2c and simple_spi: BSD-style), so it is fetched, not committed. Files land in
rtl/ip/<name>/ exactly as published.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
IP = {
    # name: (repository, commit)
    "uart16550": ("https://github.com/olofk/uart16550", "dbc4d72fd5d12423cce84a3520900b3d79bfcd9b"),
    "i2c": ("https://github.com/freecores/i2c", "3b067f00ccced753b0502024766a51f58f3e04bc"),
    "simple_spi": ("https://github.com/freecores/simple_spi", "61c39a5f79fd8477d78f7b04edf6d9d530a904af"),
    "gpio": ("https://github.com/freecores/gpio", "73eafb007e6718b1503d17ae3e0c06139109d345"),
}


def main():
    root = os.path.join(HERE, "rtl", "ip")
    os.makedirs(root, exist_ok=True)
    for name, (url, sha) in IP.items():
        d = os.path.join(root, name)
        if not os.path.isdir(os.path.join(d, ".git")):
            subprocess.check_call(["git", "init", "-q", d])
            subprocess.check_call(["git", "-C", d, "remote", "add", "origin", url])
        head = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True,
                              text=True).stdout.strip()
        if head != sha:
            subprocess.check_call(["git", "-C", d, "fetch", "-q", "--depth", "1", "origin", sha])
            subprocess.check_call(["git", "-C", d, "checkout", "-q", "FETCH_HEAD"])
        print(f"{name:11s} {sha[:12]}  {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
