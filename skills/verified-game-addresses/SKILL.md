---
name: verified-game-addresses
description: Find, check and use engine addresses, vtable slots, struct offsets and function signatures in a game plugin so that a wrong one can never run. Use this whenever you add or change a hook, call an engine function by address or library id, trust a declaration from a reverse-engineered header (CommonLib and similar), port a plugin to another game version, or diagnose a crash inside or right after a hook.
---

# Verified game addresses

A wrong address rarely fails cleanly. It corrupts memory and crashes somewhere else, later. So each address proves itself against the running game when it is installed, or that feature stays off and says so in the log.

Read the game's exe on disk before trying anything live. Respect the project's licence rules on which sources may be opened, and never commit game files or dumps of them.

## Before you use an address

1. **Work on the exact version.** Identify the exe by file version and hash. Many shipped exes are packed: if the code section looks like noise, you need an unpacked copy the user made from their own install.
2. **Find it, then confirm it a second way**: by callers, a string it uses, its vtable, or the matching function in another version. One matching byte pattern is a lead, not a proof.
3. **Read the function, not the header.** Reverse-engineered declarations are guesses. From the disassembly of the target and at least one caller, check the number of arguments and their registers, integer or float, and the return.
4. **Look for the hidden return slot.** In the Microsoft x64 convention, a member function that returns a class or a larger struct takes an extra pointer in `rdx`, so every later argument moves by one register. If callers load `rdx` with a stack address and use what comes back in `rax` as a pointer, that is it. A hook that misses it crashes the game even if it only watches.
5. **Prove that the code runs.** Disassembly shows a path exists, not that the game takes it. Confirm with one quiet, rate-limited log line before building on it.

Record per game version: id or offset, first 16 bytes, signature, how it was confirmed, and how sure you are. NOT FOUND is a valid entry and means the feature is off on that version.

## Checks at install

| What | Check before use |
|---|---|
| Function | expected first bytes at the resolved address |
| Call site to patch | the exact instruction, and that it calls the function you expect |
| Vtable slot | the pointer lies in the game's code section and its bytes match |
| Struct offset | compile-time assertion, plus a plausibility check on first use |
| Game version | known version, otherwise refuse |

If a check fails, install nothing for that feature and log the feature, version, expected and found bytes. No fallback to a nearby offset, no "try the other one": a feature that is visibly off is found in one test, a wrong guess costs many.

Another plugin may already have hooked the place, which also changes the bytes. Log what was found so you can tell the cases apart. If the hook type allows chaining, keep the previous target and call it.

Read-only checks need care too: test that a pointer is inside the module before reading through it.

## Another game version

Treat every version as its own column. Offsets often shift by a few bytes from one member on, vtables gain slots, and compilers inline functions away. Never carry a value over because its neighbours matched.

## Testing

- Corrupt one expected byte in a test build and confirm that the feature refuses and logs it.
- The start-up log lists each feature as installed or refused, with the game version.
- After a crash, compare the hook's declared signature with the disassembly first. Match the crash address with the PDB of that exact DLL.
