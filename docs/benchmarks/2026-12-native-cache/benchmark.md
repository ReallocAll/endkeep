# EndKeep cache performance across three successive backups

On this server, the [v0.5.0 release](https://github.com/ReallocAll/endkeep/releases/tag/v0.5.0) processed three snapshots in **104.70 s** on average with an existing range index. [v0.4.1](https://github.com/ReallocAll/endkeep/releases/tag/v0.4.1) took **161.20 s**. That saved **56.50 s (35.0%)** per batch. Both releases used the latest-state cache.

## Batch results

Each column is the mean of two runs. The reduction uses the ratio of the two means.

| Metric | v0.4.1 | v0.5.0 indexed | Reduction |
|---|---:|---:|---:|
| Wall time (s) | 161.20 | 104.70 | 35.0% |
| CPU time (s) | 134.12 | 95.96 | 28.5% |
| Block reads (MiB) | 17,062.14 | 6,985.50 | 59.1% |
| Block writes (MiB) | 5,888.40 | 25.49 | 99.6% |

## Where the time went

| Snapshot (UTC+8) | v0.4.1 (s) | v0.5.0 (s) | Reduction | Previous records skipped | Index (MiB) |
|---|---:|---:|---:|---:|---:|
| 04:20 | 53.22 | 36.57 | 31.3% | 87.27% | 2.17 |
| 09:20 | 53.53 | 33.59 | 37.2% | 97.81% | 2.17 |
| 14:10 | 54.43 | 34.52 | 36.6% | 96.34% | 2.17 |

Across the three steps, mean clone time per snapshot went from 8.24 s to 0.06 s. Mean native comparison and encoding time went from 45.33 s to 34.70 s. The engine scans the entire current state. A matching range lets it skip the corresponding records in the previous database. Skip percentages describe records, not bytes or total time.

## First use after upgrading

With the same starting database but no range index, v0.5.0 took **122.02 s** for the batch in one additional run. The first step took 53.55 s and compared the previous database in full. The next two steps used the newly written index and took 33.87 and 34.58 s. This one run is reported separately.

## Individual runs in execution order

| Run | Release | Wall (s) | CPU (s) | Reads (MiB) | Writes (MiB) |
|---|---|---:|---:|---:|---:|
| A1 | 0.4.1 | 160.88 | 134.09 | 16,522.10 | 5,888.40 |
| B1 | 0.5.0 | 104.38 | 96.02 | 6,910.87 | 25.49 |
| B2 | 0.5.0 | 105.02 | 95.90 | 7,060.12 | 25.48 |
| A2 | 0.4.1 | 161.51 | 134.16 | 17,602.18 | 5,888.40 |
| M | 0.5.0 | 122.02 | 112.87 | 8,263.36 | 25.50 |

## Workload and controls

- On December 19, 2026, the benchmark ran in a private directory on one live Linux server. The host had four virtual CPUs (AMD EPYC 7K62), about 3.6 GiB RAM, ext4 and Python 3.15.0. Each run used its own unmodified Linux release wheel and bundled engine, CPUs 1–3, nice 15, best-effort I/O priority 7, Zstd level 6 and four configured compression threads.
- The starting point was a copy of the December 18 19:02:13 shutdown world, processed once on top of a private history ending at 18:35:10. Its state digest matched the earlier independent reference. The benchmark reset the same 47-point history and database before every batch. A1, A2 and M began without ranges.idx. B1 and B2 began with the seed index.
- The 04:20:05 input combined a copy of the saved latest-state database with the matching archived sidecar. Its physical layout can differ from the original capture. The 09:20:07 and 14:10:02 inputs were independent copies of pending RAW captures. Together the three inputs contained 6,157,006,515 bytes. This sequence omits intervening overnight captures.
- Each batch timed one LOGIC_ONLY maintenance call, including the work clone, logical comparison, compression, object and manifest publication, cache update and disposal of each processed RAW copy. Input preparation, capture, retention rollover, garbage collection and independent replay were outside the timer. No live backup queue was processed.
- Only the private source copies and starting cache received per-file fdatasync and POSIX_FADV_DONTNEED before timing. The kernel can retain pages. No global page-cache flush was used. The second and third steps inherit cache state from the previous step. The harness recorded elapsed time with a monotonic clock and CPU and block I/O deltas with getrusage for the parent and reaped children. Linux block counts were converted at 512 bytes per block. This measures process-accounted I/O, not device traffic or repository size.
- The releases ran in A–B–B–A order to reduce order bias. Wrappers observed cloning, the native call and each logicalization without changing their results. Only three distinct transitions were measured on a shared host. These runs cannot estimate fleet-wide improvements or tail latency. Both optimizations were enabled together.

## Integrity checks

All 15 snapshot operations used the cache path. At each time point all five runs produced identical snapshot metadata, state hashes, logical and compressed DELTA hashes, sidecar hashes and change counts. The first two states also matched earlier references. The v0.4.1 engine independently replayed the complete 50-point chains from A1 and B1. Both ended at 7,379,705 records and 12,004,245,235 value bytes with the same SHA-256 digest.

[Batch measurements](batches.csv) · [Per-snapshot measurements and checksums](snapshots.csv) · [Wheel and executable hashes](SHA256SUMS.txt)
