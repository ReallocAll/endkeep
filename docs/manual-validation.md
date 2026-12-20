# Release checks

Use a disposable BDS world and repository. Record OS, filesystem, software
versions, config and recovery point IDs.

## Installation and backup

1. Place the release wheel in `plugins/` on Windows and Linux. Check that
   unmodified Endstone installs dependencies and loads the plugin.
2. Follow [quick start](../README.md#quick-start) on empty storage. Check the
   same number and name before and after maintenance. Export both copies.
3. Schedule capture and maintenance for the same minute. Confirm capture runs
   first. Check that the first maintenance entry runs full maintenance even
   when it is not the earliest time.
4. Check retention, low-space handling and reload. With `enabled = false`,
   capture and scheduled work must stop; other manual operations must work.

## Upgrade and operator menu

- Open a copy of a 0.5 repository with both compressed and uncompressed backups.
  Check schedules, names, numbers and the preservation of custom comments after two reloads.
- Upgrade a 0.6 configuration with `commands.confirm_delete = false`. Check
  that `commands.require_confirmation` remains false after a reload. Re-enable
  confirmation before testing cancellation.
- Create a named backup in game. Check manual, date and pinned filters, profile selection,
  task progress and cancellation. Cancel a deletion and confirm the backup still exists.
- Pin alternating points, expire the others and restore each survivor. Verify the chain
  after interruption. Test explicit deletion of a pin and renumbering separately.
- Check console fallback, client locale and an incomplete custom translation.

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
4. Run `/backup verify deep` and check the verified count. [Export A](recovery.md#export-from-a-running-server)
   online, stop the server and [restore B](recovery.md#restore-without-endstone)
   offline. Verify the restored files and LevelDB before opening either world.
5. Start each restored world in isolation with `enabled = false`. Check the
   block, score and rule. Resume backups on one restored world with the
   original name and repository; verify the new history.

Also compare an immediate capture after a change with one taken after a clean
save and restart. Distinguish unsaved changes from recovery failures.

Export the same backup before and after maintenance. Boot each copy in
isolation and compare it with the persisted values.

## Failure handling

- [Recover an uncompressed backup](recovery.md#uncompressed-backups); check the export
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
[published results](benchmarks/2026-12-49-snapshots/benchmark.md) distinct
from current-engine measurements.

## Restore and freeze

- On native Endstone, save a named point, then run `backup restore <id>`.
  Cancel the prompt and verify that `backup confirm` does nothing. Repeat,
  confirm and cancel after the ready message. Check that schedules resume.
- Restore again. Add a scoreboard objective after the ready message, then
  stop normally. Check the restored world after one restart. Compress the
  new unpinned backup and restore it. The late objective must return.
- Repeat with `restore.backup_before_restore = false` on a disposable world.
  Check that the backup count stays unchanged and the staging folder is gone.
- Force exit during preparation and before shutdown. Check the startup report,
  the active world and the absence of another switch on the following restart.
  Test insufficient import space and a blocked rename on NTFS. Preserve the
  previous world if import or rollback cannot complete.
- Request a freeze during capture. Wait for the frozen message, try a write
  from a form opened earlier and check that it fails. Copy the folder, unfreeze
  and verify a new backup succeeds. On the other OS, run `python endkeep.py`
  from the copy with only Python 3.9 installed. Restore and check the world.
- Trigger an automatic task failure with and without administrators online.
  Check late delivery, permission filtering, duplicate suppression and recovery.
