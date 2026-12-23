---
name: deck-install-and-logs
description: Install a mod build on a Steam Deck (or another Linux gaming machine) over SSH safely, prove the right files arrived, and fetch the game's logs afterwards. Use this whenever a build should go onto the Deck, the user is about to test in game, asks whether the new version is installed, says a test finished, or a field result doesn't fit the build you expected.
---

# Installing on the Deck and collecting logs

Each in-game test costs the user real time. Two mistakes waste it most often: the wrong mod folder, and an old DLL still running.

Take host and paths from the project's private notes or ask once. Don't write them into a public repo.

## Install

1. **Find the list being played.** With several mod lists, compare the change times of the plugin's log in each. The newest is the one in use.
2. **Check how that folder is kept in step.** If a sync tool such as Syncthing owns it, install into the synced folder on the PC and wait for the Deck to match. Copying to both sides creates conflicts.
3. **Install only what the user agreed to,** and only while the game is closed:

```
scripts/deck.sh install <ssh-host> <remote-dir> <file>...
```

It waits for the Deck to wake, refuses while the game runs, keeps the old file in a backup folder, uploads under a temporary name and compares SHA-256 before and after swapping. Pass the plugin folder itself as `<remote-dir>`. Plugins that share an interface go in together, in one call.

4. **Tell the user what to do**: quit the game fully and start it again. Loading a save does not reload a plugin.

A timeout usually means the Deck is asleep. Say so and wait. Never close the user's game to get an install through.

## Confirm it runs

Read the version line at the top of the plugin's log and the log's change time. An old version or an old time means the test ran on the old build, so discard the result.

## Collect logs

```
scripts/deck.sh logs <ssh-host> <local-dir> <remote-log>...
```

Copy logs before the next start, because most plugins overwrite them. Keep one folder per session with the DLL's hash and its PDB.

- Clocks differ: note both `date` outputs before matching times.
- Plugins that write to the game folder may end up in the mod manager's overwrite folder, others in the Wine prefix under `Documents/My Games`.
- Search the whole log. A conclusion drawn from its last lines is often wrong.
- "No line found" may mean that the log was cut off, the option was off or the text changed. Check that such lines appear at all.

Report the test's own result, the errors, and what the log cannot tell.
