from pathlib import Path
import json,csv,statistics as st,zipfile
data=json.loads(Path('measurements.json').read_text())
runs=['A1','B1','B2','A2','M']
metrics=['wall_s','cpu_s','read_mib','write_mib']
series=[r['snapshot'] for r in data['A1']['rows']]
assert series==['20261219-042005','20261219-092007','20261219-141002']
def mean(names,key,i=None):
 return st.mean((data[r]['total'] if i is None else data[r]['rows'][i])[key] for r in names)
def pct(a,b):return (1-b/a)*100
A=['A1','A2'];B=['B1','B2']
batch=[];detail=[]
for name in runs:
 x=data[name];version='0.4.1' if name in A else '0.5.0'
 batch.append(dict(run=name,version=version,**x['total']))
 assert [d['snapshot'] for d in x['rows']]==series
 for i,d in enumerate(x['rows']):
  t=d['tail'];r=d['result']
  assert t==data['A1']['rows'][i]['tail']
  assert r['raw_deleted'] and d['mode'].endswith('-cache')
  assert d['index_before']==(name in B or (name=='M' and i!=0))
  assert d['previous']==([7353654]+[e['tail']['records'] for e in x['rows'][:-1]])[i]
  detail.append(dict(run=name,version=version,snapshot=d['snapshot'],input_bytes=[2045479540,2053527359,2057999616][i],**{k:d[k] for k in metrics+['clone_s','engine_s','mode','index_before','index_bytes','previous','skipped','load']},**{k:r[k] for k in ['records','value_bytes','unchanged','changed','inserted','deleted','logical_bytes','compressed_bytes']},state_sha256=t['state_sha256'],delta_sha256=t['object']['logical_sha256'],compressed_delta_sha256=t['object']['compressed_sha256'],sidecar_sha256=t['sidecar']['logical_sha256'],compressed_sidecar_sha256=t['sidecar']['compressed_sha256']))
for name,rows in [('batches',batch),('snapshots',detail)]:
 with open(name+'.csv','w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
for r in ['A1','B1']:
 replay=data[r+'.replay'];tail=data[r]['rows'][-1]['tail']
 assert replay['sha256']==tail['state_sha256'] and replay['records']==tail['records'] and replay['value_bytes']==tail['value_bytes']
def table():
 for label,key in zip(('Wall time (s)','CPU time (s)','Block reads (MiB)','Block writes (MiB)'),metrics):
  a,b=mean(A,key),mean(B,key)
  yield f'| {label} | {a:,.2f} | {b:,.2f} | {pct(a,b):.1f}% |'
def points():
 for i,s in enumerate(series):
  a,b=mean(A,'wall_s',i),mean(B,'wall_s',i)
  d=data['B1']['rows'][i]
  assert d['skipped']==data['B2']['rows'][i]['skipped']
  yield f'| {s[9:11]}:{s[11:13]} | {a:.2f} | {b:.2f} | {pct(a,b):.1f}% | {d["skipped"]/d["previous"]:.2%} | {d["index_bytes"]/2**20:.2f} |'
def raw():
 for b in batch:
  yield '| '+b['run']+' | '+b['version']+' | '+' | '.join(f'{b[k]:,.2f}' for k in metrics)+' |'
def lines(g):return '\n'.join(g)
a,b,m=[mean(x,'wall_s') for x in [A,B,['M']]]
doc=f"""# EndKeep cache performance across three successive backups

On this server, the [v0.5.0 release](https://github.com/ReallocAll/endkeep/releases/tag/v0.5.0) processed three snapshots in **{b:.2f} s** on average with an existing range index. [v0.4.1](https://github.com/ReallocAll/endkeep/releases/tag/v0.4.1) took **{a:.2f} s**. That saved **{a-b:.2f} s ({pct(a,b):.1f}%)** per batch. Both releases used the latest-state cache.

## Batch results

Each column is the mean of two runs. The reduction uses the ratio of the two means.

| Metric | v0.4.1 | v0.5.0 indexed | Reduction |
|---|---:|---:|---:|
{lines(table())}

## Where the time went

| Snapshot (UTC+8) | v0.4.1 (s) | v0.5.0 (s) | Reduction | Previous records skipped | Index (MiB) |
|---|---:|---:|---:|---:|---:|
{lines(points())}

Across the three steps, mean clone time per snapshot went from {st.mean(mean(A,'clone_s',i) for i in range(3)):.2f} s to {st.mean(mean(B,'clone_s',i) for i in range(3)):.2f} s. Mean native comparison and encoding time went from {st.mean(mean(A,'engine_s',i) for i in range(3)):.2f} s to {st.mean(mean(B,'engine_s',i) for i in range(3)):.2f} s. The engine scans the entire current state. A matching range lets it skip the corresponding records in the previous database. Skip percentages describe records, not bytes or total time.

## First use after upgrading

With the same starting database but no range index, v0.5.0 took **{m:.2f} s** for the batch in one additional run. The first step took {mean(['M'],'wall_s',0):.2f} s and compared the previous database in full. The next two steps used the newly written index and took {mean(['M'],'wall_s',1):.2f} and {mean(['M'],'wall_s',2):.2f} s. This one run is reported separately.

## Individual runs in execution order

| Run | Release | Wall (s) | CPU (s) | Reads (MiB) | Writes (MiB) |
|---|---|---:|---:|---:|---:|
{lines(raw())}

## Workload and controls

- On December 19, 2026, the benchmark ran in a private directory on one live Linux server. The host had four virtual CPUs (AMD EPYC 7K62), about 3.6 GiB RAM, ext4 and Python 3.15.0. Each run used its own unmodified Linux release wheel and bundled engine, CPUs 1–3, nice 15, best-effort I/O priority 7, Zstd level 6 and four configured compression threads.
- The starting point was a copy of the December 18 19:02:13 shutdown world, processed once on top of a private history ending at 18:35:10. Its state digest matched the earlier independent reference. The benchmark reset the same 47-point history and database before every batch. A1, A2 and M began without ranges.idx. B1 and B2 began with the seed index.
- The 04:20:05 input combined a copy of the saved latest-state database with the matching archived sidecar. Its physical layout can differ from the original capture. The 09:20:07 and 14:10:02 inputs were independent copies of pending RAW captures. Together the three inputs contained 6,157,006,515 bytes. This sequence omits intervening overnight captures.
- Each batch timed one LOGIC_ONLY maintenance call, including the work clone, logical comparison, compression, object and manifest publication, cache update and disposal of each processed RAW copy. Input preparation, capture, retention rollover, garbage collection and independent replay were outside the timer. No live backup queue was processed.
- Only the private source copies and starting cache received per-file fdatasync and POSIX_FADV_DONTNEED before timing. The kernel can retain pages. No global page-cache flush was used. The second and third steps inherit cache state from the previous step. The harness recorded elapsed time with a monotonic clock and CPU and block I/O deltas with getrusage for the parent and reaped children. Linux block counts were converted at 512 bytes per block. This measures process-accounted I/O, not device traffic or repository size.
- The releases ran in A–B–B–A order to reduce order bias. Wrappers observed cloning, the native call and each logicalization without changing their results. Only three distinct transitions were measured on a shared host. These runs cannot estimate fleet-wide improvements or tail latency. Both optimizations were enabled together.

## Integrity checks

All 15 snapshot operations used the cache path. At each time point all five runs produced identical snapshot metadata, state hashes, logical and compressed DELTA hashes, sidecar hashes and change counts. The first two states also matched earlier references. The v0.4.1 engine independently replayed the complete 50-point chains from A1 and B1. Both ended at {tail['records']:,} records and {tail['value_bytes']:,} value bytes with the same SHA-256 digest.

[Batch measurements](batches.csv) · [Per-snapshot measurements and checksums](snapshots.csv) · [Wheel and executable hashes](SHA256SUMS.txt)
"""
Path('benchmark.md').write_text(doc)
print(doc[:1600])
with zipfile.ZipFile('EndKeep-v0.5.0-cache-benchmark.zip','w',zipfile.ZIP_DEFLATED) as z:
 for name in ['benchmark.md','snapshots.csv','batches.csv','SHA256SUMS.txt','measurements.json','build_report.py']:z.write(name)
