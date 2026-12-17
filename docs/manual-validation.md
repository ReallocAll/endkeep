# Release checks

Use a disposable BDS world and repository. Record OS, filesystem, software
versions, config and recovery point IDs.

## Installation and backup

1. Place the release wheel in `plugins/` on Windows and Linux. Check that
   unmodified Endstone installs dependencies and loads the plugin.
2. Follow [quick start](../README.md#quick-start) on empty storage. Check the
   pending snapshot before maintenance and committed point afterward.
3. Schedule capture and maintenance for the same minute. Confirm capture runs
   first. Check that the first maintenance entry runs full maintenance even
   when it is not the earliest time.
4. Check retention, low-space handling and reload. With `enabled = false`,
   capture and scheduled work must stop; other manual operations must work.

## Recovery

Enable cheats and keep the test chunk loaded using a nearby player or
`tickingarea add circle 0 80 0 1 ek true`. Wait for the chunk after each restart.

1. Create state A at an empty Overworld location:

   ```text
   setblock 0 80 0 gold_block
   scoreboard objectives add ekcheck dummy
   scoreboard players set Probe ekcheck 11
   gamerule dodaylightcycle false
   ```

2. Check the state, stop normally, restart and repeat the checks. Capture,
   run maintenance and record the ID.

   ```text
   testforblock 0 80 0 gold_block
   scoreboard players list Probe
   gamerule dodaylightcycle
   ```

3. Repeat for state B: `diamond_block`, score `22` and rule `true`.
   Reuse the objective and record a distinct ID.
4. Run `/backup verify deep` and check `PASS`. [Export A](recovery.md#export-from-a-running-server)
   online, stop the server and [restore B](recovery.md#restore-without-endstone)
   offline. Verify the restored files and LevelDB before opening either world.
5. Start each restored world in isolation with `enabled = false`. Check the
   block, score and rule. Resume backups on one restored world with the
   original name and repository; verify the new history.

Also compare an immediate capture after a change with one taken after a clean
save and restart. Distinguish unsaved changes from recovery failures.

## Failure handling

- [Recover a pending snapshot](recovery.md#pending-snapshots); check the export
  and preservation of the source.
- Interrupt capture and repository operations. Verify committed history after
  restart; test delete, rollover and cleanup on a copy.
- Check that failed verification blocks destructive operations and restore
  refuses to overwrite a directory.
- On Windows, test file locking, junctions and interrupted renames. Clean
  shutdown does not establish power-loss durability.

## Recording performance

Record world size, workload, hardware, settings and measurement window.
Measure capture, maintenance and restore separately, including peak memory
of server and child processes. Compare MSPT against the same load without backup.

Report repository and total storage separately, including cache, pending
snapshots, exports and peak temporary space. Keep
[historical results](benchmarks/2026-10-38-snapshots/benchmark.md) distinct
from current-engine measurements.
