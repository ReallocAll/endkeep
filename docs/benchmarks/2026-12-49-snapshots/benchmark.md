# Storage benchmark for 49 recovery points

One live Bedrock server retained **49 recovery points in 1.79 GiB** over eight days, from December 10 at 04:20 to December 18 at 04:20, 2026 (UTC+8). All 49 points were restored and verified.

The repository used **98.05% less space** than the 91.81 GiB of original captures
and **98.37% less** than the 109.58 GiB of separate TAR + Zstd-6 archives made
from restored worlds.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="cumulative-storage-dark.svg">
  <img src="cumulative-storage.svg" alt="Across 49 recovery points, captures totaled 91.81 GiB and separate TAR + Zstd-6 archives totaled 109.58 GiB. EndKeep compressed objects grew from 1.690 to 1.766 GiB.">
</picture>

The [cumulative measurements](cumulative.csv) follow the December production chain in capture order. Each step adds the original capture size, the independent archive size and any new compressed database and sidecar objects. The lower panel magnifies the object series. At 49 points those objects totaled **1.766 GiB** before filesystem allocation and repository metadata.

## Storage for all 49 points

| Storage | GiB | Savings with production repository |
|---|---:|---:|
| Captured file bytes | 91.8103 | 98.05% |
| Restored file bytes | 109.6628 | 98.37% |
| ZIP-6 | 109.0408 | 98.36% |
| TAR + Zstd-1 | 109.6381 | 98.37% |
| TAR + Zstd-6 | 109.5829 | 98.37% |
| Production repository | 1.7899 | — |
| Rebuilt repository | 1.7674 | — |

The production measurement covers the allocated size of the repository, including metadata (1,921,921,024 bytes, generation 500). It excludes pending RAW snapshots, working files, exports and the rebuildable latest-state cache. The cache alone occupied another 1.90 GiB at measurement time. Budget additional disk space for those files.

The capture logs describe the original world files. The archive tests used worlds restored with the fast profile, which produced larger LevelDB files. This explains why the compressed archives can exceed the original capture total. The 98.37% figure compares independent archives of restored worlds with the production repository. It does not measure compression of the original RAW files or compare other deduplicating tools.

## How retention affects storage

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="retention-dark.svg">
  <img src="retention.svg" alt="From one to 49 retained points, the rebuilt repository grew from 1,794 to 1,810 MiB while independent Zstd-6 archives grew from 2,335 to 112,213 MiB.">
</picture>

This experiment used a separate repository rebuilt by [EndKeep v0.4.1](https://github.com/ReallocAll/endkeep/releases/tag/v0.4.1). Each step ran full maintenance and retained the newest points. The 49-point total differs slightly from production because the rebuild created a fresh repository.

| Retained | Rebuilt repo MiB | Zstd-6 MiB | Savings |
|---:|---:|---:|---:|
| 49 | 1809.83 | 112212.88 | 98.39% |
| 38 | 1806.81 | 87360.79 | 97.93% |
| 28 | 1802.99 | 64586.47 | 97.21% |
| 14 | 1798.83 | 32486.44 | 94.46% |
| 7 | 1796.45 | 16324.33 | 89.00% |
| 3 | 1794.38 | 7003.66 | 74.38% |
| 1 | 1794.25 | 2334.53 | 23.14% |

## Method and validation

1. Restore one point at a time into a fresh directory with the fast profile. Reopen each database and replay it into the test repository. All 49 record counts, state digests and sidecar digests matched the source manifest.
2. Measure independent ZIP archives with Python DEFLATE level 6 and TAR streams with single-threaded Zstd at levels 1 and 6. Count archive bytes and remove the restored input before moving on. For example, the Zstd-6 measurement used the following command.

   ```sh
   tar -C "$world" -cf - . | zstd -T1 -6 -q -c | wc -c
   ```

3. Measure allocated repository bytes with `du -sB1`. After every retention step, compare the remaining state digests with the corresponding suffix of the original chain.

The December 19 replay used Linux x86-64, four virtual CPUs (AMD EPYC 7K62), Python 3.15.0, GNU tar 1.35 and Zstd 1.5.7.

## Timing context

The production rows span historical versions. The other rows measure isolated v0.4.1 runs on restored inputs. The first restore ran without CPU affinity. The cache-enabled series includes BASE creation. The three cache-disabled measurements disabled only the application cache. They are too few for a paired speed comparison. See the [v0.5.0 cache benchmark](../2026-12-native-cache/benchmark.md) for the separate release comparison.

| Seconds | n | Mean | P50 | P95 | Max |
|---|---:|---:|---:|---:|---:|
| Production hold | 49 | 7.191 | 6.829 | 7.339 | 29.003 |
| Production stage_copy | 49 | 6.917 | 6.517 | 6.960 | 28.326 |
| Production elapsed | 49 | 52.336 | 51.570 | 53.900 | 86.068 |
| restore | 49 | 100.923 | 100.830 | 102.240 | 103.160 |
| zip6 | 49 | 82.078 | 82.170 | 83.010 | 84.990 |
| zstd1 | 49 | 8.221 | 8.300 | 8.890 | 9.530 |
| zstd6 | 49 | 8.739 | 8.690 | 9.070 | 9.480 |
| Replay, cache enabled | 49 | 71.643 | 70.990 | 73.320 | 96.140 |
| Replay, cache disabled | 3 | 67.490 | 66.910 | 68.830 | 68.830 |

## Measurements

- [Original captures and production timings](production.csv) use bytes for original capture sizes and seconds for hold, stage_copy and elapsed.
- [Per-point replay and archive measurements](snapshots.csv) use raw_bytes for the restored input, repo and cache for allocated bytes, and zip6, zstd1 and zstd6 for archive bytes. Zstd-19 was sampled on three points only.
- [Retention measurements](retention.csv) and [aggregate totals](summary.json) use bytes. The raw total refers to restored files.
- [Resource measurements](resources.csv) include elapsed time, CPU time and GNU time peak RSS per process. The hot and cold labels refer to the application cache settings above.
