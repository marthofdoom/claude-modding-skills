---
name: windows-mod-build-on-linux
description: Build a Windows game plugin DLL (SKSE, SFSE or similar C++ with CMake, Ninja and vcpkg) on Linux with the real MSVC compiler under Wine, and prove that the DLL belongs to the commit you think it does. Use this for local builds of a mod, setting up msvc-wine, compile checks before a push, CI being slow or down, compiler crashes under Wine, or doubt about which build is installed or released.
---

# Building Windows mods on Linux

The compiler is Microsoft's own, run through Wine (the `msvc-wine` project), so compile errors match CI closely. A green build proves that the code compiles, not that it works in the game.

## One-time setup

1. Install `cmake`, `ninja` and Wine. Unpack MSVC and the Windows SDK with `msvc-wine` into a toolchain folder outside every repo. The user accepts Microsoft's licence themselves.
2. Put `vcpkg` beside it, with a binary cache folder so dependencies build once.
3. Copy the project's overlay triplet if it has one. Plugins commonly use static libraries with the dynamic CRT (`x64-windows-static-md`).
4. Prove the setup: build a commit whose CI is known green before trusting a local result.

## Building

```
MODBUILD_TOOLCHAIN=<folder> scripts/build.sh <source-dir> <build-dir> [extra cmake args]
```

`<source-dir>` holds the `CMakeLists.txt`, which is often a subfolder such as `native/`. The script configures once and then builds incrementally. Read it before the first use: triplet, compiler flags and job count are variables at the top, and the flags must match the project's CI.

- One build folder per worktree and variant (release, dev). Two agents in one folder corrupt each other's results.
- `error C1001` (internal compiler error) under Wine is usually the environment. The script retries once; if it returns, treat it as real.
- After changing CMake options, or when the version stamp comes from configure time, use a fresh build folder. An incremental build can carry an old stamp.
- Check the exit code, not the last lines of a piped log. A pipe into `tail` hides a failed build.

## Proving which build it is

"The fix didn't work" is often "the old DLL was running". For every build that leaves the machine, note three things together: commit SHA, clean tree (`git status --porcelain` empty), and `sha256sum` of the DLL.

- From CI: check that the run's `headSha` is your commit and its result is `success`. The newest green run may belong to the commit before.
- Dev-only code: search the release DLL for a string only the dev build has. Expect no hits, and check that the same search does hit the dev DLL.
- Keep the PDB with the DLL. Crash addresses are useless without the matching one.

## What to ship

A local build is a good gate for merging. Release the CI build of the merged commit unless the project says otherwise, since anyone can trace it.
