# Release checks

Use a disposable BDS world and a copy of the backup repository. Record the
OS, filesystem, BDS, Endstone, Python and EndKeep versions, the configuration
and the IDs under test. These checks complement automated tests.

## Installation and backup

1. Install the release wheel on supported platforms and Python versions.
   Use pip on Windows and check both installation methods on Linux.
   Confirm the plugin and its dependencies load on unmodified Endstone.
2. Follow the [quick start](../README.md#quick-start) on empty storage. Confirm
   the captured ID is pending before maintenance and listed after it.
3. Schedule capture and maintenance for the same minute. Check that maintenance
   waits for capture and processes that snapshot. Put the first maintenance
   time later in the day and confirm only that entry runs full maintenance.
4. Check retention, low-space protection and reload. With `enabled = false`,
   check that new captures and scheduled runs stop and manual maintenance,
   verification and export still work.

## Recovery

Test two different saved states of the same world. Enable cheats on the test
server and keep a player near the chosen Overworld coordinates so the chunk
is loaded. Use an empty location. The example uses `0 80 0`.

1. Set up state A in the server console.

   ```text
   setblock 0 80 0 gold_block
   scoreboard objectives add ekcheck dummy
   scoreboard players set Probe ekcheck 11
   gamerule dodaylightcycle false
   ```

2. Check the values below. Stop the server normally, restart it and repeat the
   checks before capture. If the values changed, investigate the source save
   first. Capture, run maintenance and record the committed ID for A.

   ```text
   testforblock 0 80 0 gold_block
   scoreboard players list Probe
   gamerule dodaylightcycle
   ```

3. For state B, change the block to `diamond_block`, the score to `22` and the
   rule to `true`. Reuse the objective. Repeat the save, restart and capture
   checks with the new expected values. Record a distinct ID for B.
4. Run `/backup verify deep` and wait for `PASS`. [Export A](recovery.md#export-from-a-running-server),
   stop the server and [restore B offline](recovery.md#restore-without-endstone)
   by ID into a new directory. Check the files and LevelDB data before opening
   either result in BDS.
5. Launch each copy on an isolated test server with backups disabled. Check
   the block, score and rule against the corresponding state. Record actual
   results for both IDs. A successful start or matching hashes alone can't
   establish that the expected in-game changes reached the snapshot.

In a separate run, capture immediately after a change. Compare the result with
a capture made after a clean save and restart. Record differences separately
from recovery failures on the confirmed saved states.

## Failure handling

- Preserve a pending snapshot before maintenance and follow the
  [isolated recovery procedure](recovery.md#pending-snapshots). Check the
  exported world and confirm the source copy stayed intact.
- On disposable storage, exercise two captures within one second with a
  completed maintenance run between them. Record both IDs and preserve
  pending data before restarting. Flag any ID reuse or loss of the second state.
- Interrupt capture and repository operations at different stages. Check that
  restart recovery preserves committed snapshots. Test delete, rollover and
  cleanup on a copy, then verify the remaining recovery points.
- Ensure failed integrity checks block destructive operations. Try restoring
  to an existing directory and confirm its contents stay unchanged.
- On Windows, verify file locking, junction handling and interrupted
  renames. Clean shutdown tests do not establish sudden-power-loss durability.

## Recording performance

When publishing a new benchmark, record the world size, workload, hardware,
settings and sample window. Measure capture, maintenance and restore times
separately. Record peak memory for the server and its child processes. Compare
server tick times (MSPT) during capture and maintenance with a comparable
period under the same load without a backup running.

Report `repo/` and the entire backup folder separately. Include the cache,
pending snapshots, temporary peak space and any exports in the breakdown.
Keep the [historical storage comparison](benchmarks/2026-10-38-snapshots/benchmark.md)
separate from measurements of the current engine.
