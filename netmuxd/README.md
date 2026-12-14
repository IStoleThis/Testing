# netmuxd build

Wi-Fi mode runs [netmuxd](https://github.com/jkcoxson/netmuxd), which finds phones on the network. The x86_64 binary in netmuxd's own v0.4.4 release doesn't start on many computers:

- It crashes with "Illegal instruction" (SIGILL) before it prints anything on processors without AVX, such as Atom, Celeron and Pentium Silver chips and Core processors older than Haswell (2013). The crash happens in AWS-LC's CPU feature check (`OPENSSL_cpuid_setup`), which runs at startup: its C code was compiled with AVX turned on, so the check that should decide whether AVX may be used already uses it. That binary was compiled with GCC 15.
- It needs glibc 2.38 or newer, which rules out Ubuntu 22.04, Linux Mint 21 and Debian 12.

`.github/workflows/build-netmuxd.yml` builds the same version from source, with the same `Cargo.lock`, as static musl binaries for the baseline instruction sets (`-march=x86-64`, `-march=armv8-a`). Code that needs newer instructions, like AWS-LC's AES and SHA routines, is still used when the processor has them, because AWS-LC picks it at runtime. The workflow checks that the x86_64 binary starts in QEMU on Nehalem, Westmere and Denverton (Atom) processors, then publishes both binaries as the release named in `versions.env`.

To build a newer netmuxd, change `NETMUXD_TAG`, `NETMUXD_COMMIT` and `RELEASE_TAG` in `versions.env`, and `NETMUXD_RELEASE` in `main.py` to the same release tag.
