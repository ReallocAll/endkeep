from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .manifest import RepositoryManifest


@dataclass(frozen=True)
class RetentionDecision:
    first_retained_index: int
    removed_snapshots: tuple[str, ...]
    retained_snapshots: tuple[str, ...]


def select_retention(
    manifest: RepositoryManifest,
    *,
    keep_days: int,
    keep_last: int,
    pinned: set[str] | frozenset[str] = frozenset(),
    now: datetime | None = None,
) -> RetentionDecision:
    """Keep pinned points in addition to the ordinary retention window."""
    if keep_days < 0 or keep_last < 0:
        raise ValueError("retention values cannot be negative")
    if keep_days == 0 and keep_last == 0:
        raise ValueError("retention must keep at least one recovery point")

    chain = manifest.chain
    current = now or datetime.now().astimezone()
    if current.tzinfo is None:
        current = current.astimezone()

    age_index = len(chain)
    if keep_days > 0:
        cutoff = current - timedelta(days=keep_days)
        for index, node in enumerate(chain):
            captured = datetime.fromisoformat(node.captured_at)
            if captured.tzinfo is None:
                captured = captured.astimezone()
            if captured >= cutoff:
                age_index = index
                break

    keep = {n.snapshot for n in chain[age_index:]} | pinned | {chain[-1].snapshot}
    if keep_last:
        keep.update([n.snapshot for n in chain if n.snapshot not in pinned][-keep_last:])
    return RetentionDecision(
        first_retained_index=next(i for i, n in enumerate(chain) if n.snapshot in keep),
        removed_snapshots=tuple(n.snapshot for n in chain if n.snapshot not in keep),
        retained_snapshots=tuple(n.snapshot for n in chain if n.snapshot in keep),
    )
