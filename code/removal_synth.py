"""Simulated reposts with a known answer, to check removal_panel.py and removal_matched.py end to end.

  python removal_synth.py <directory> <seed> <rerouted share> [departures|takedowns]

The simulation has the features that could mislead the estimator:
  - volumes with heavy tails, between receivers, relays and authors;
  - authors that come and go: the interest of a receiver in an author starts and ends, so whoever is chosen in the definition window fades later;
  - ups and downs of each receiver from week to week, common to everything they repost;
  - background flow by other routes also for the authors who seem to come only through the relay;
  - departures dated by the last transmission of the relay, which stops being used at a random moment.
Rule: once a relay is gone, each repost that would have been made through it is made by another route with probability <rerouted share>, and
otherwise is not made. So the rerouted share is the same for every class of author, and the loss is what the relay carried times one minus it.
truth.parquet keeps, by receiver, relay and author, the reposts that the relay would have carried after the date and how many were moved, to
compute the answer on the very authors that the panel selects (removal_synth_check.py).
"""
import datetime as dt
import json
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

DAY = 86400 * 1_000_000
WEEK = 7 * DAY
ts = lambda s: int(dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc).timestamp()) * 1_000_000
START, END = ts('2025-06-01'), ts('2026-10-15')
N_RECV, N_GONE, N_STAY = 2600, 420, 700


def main():
    out, seed, share = Path(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])
    mode = sys.argv[4] if len(sys.argv) > 4 else 'departures'
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    n_rel, weeks = N_GONE + N_STAY, int(np.ceil((END - START) / WEEK))
    gone_at = np.full(n_rel, END + 100 * WEEK)
    gone_at[:N_GONE] = rng.integers(ts('2025-10-15'), ts('2026-07-20'), N_GONE)
    # pairs: each receiver uses between two and six relays, one or two of them among those that will go
    recv, rel = [], []
    for v in range(N_RECV):
        a = rng.choice(N_GONE, rng.integers(1, 3), replace=False)
        b = N_GONE + rng.choice(N_STAY, rng.integers(1, 5), replace=False)
        recv += [v] * (len(a) + len(b))
        rel += list(a) + list(b)
    recv, rel = np.array(recv), np.array(rel)
    k = rng.geometric(1 / 14, len(recv)) + 2                                                       # authors per pair
    pair = np.repeat(np.arange(len(recv)), k)
    n = len(pair)
    v, r = recv[pair], rel[pair]
    author = np.arange(n) + 10_000_000                                                             # each author belongs to one pair
    level = np.exp(rng.normal(0, 0.8, N_RECV))[v] * np.exp(rng.normal(0, 0.5, n_rel))[r]
    by_relay = 0.10 * level * np.exp(rng.normal(0, 1.1, n))
    kind = rng.random(n)
    others = np.where(kind < 0.6, 0.012 * level, 0.35 * level * np.exp(rng.normal(0, 1.2, n)))    # 60 %: almost nothing by other routes
    born = START + (rng.random(n) * 1.5 - 0.7) * (END - START)
    dies = born + rng.exponential(60, n) * WEEK
    mood = np.zeros((N_RECV, weeks))
    x = rng.normal(0, 0.45, N_RECV)
    for w in range(weeks):
        x = 0.8 * x + rng.normal(0, 0.27, N_RECV)
        mood[:, w] = np.exp(x)
    rows = []
    for w in range(weeks):
        t0 = START + w * WEEK
        on = (born < t0 + WEEK) & (dies > t0)
        for route, rate in ((1, by_relay), (0, others)):
            i = np.repeat(np.arange(n), rng.poisson(np.where(on, rate * mood[v, w], 0)))
            t = t0 + (rng.random(len(i)) * WEEK).astype(np.int64)
            ok = (t < END) & (t >= born[i]) & (t < dies[i])
            rows.append(np.stack([i[ok], t[ok], np.full(ok.sum(), route)], 1))
    i, t, route = np.concatenate(rows).T
    after = (route == 1) & (t >= gone_at[r[i]])                                                     # what a relay that is gone would have carried
    moved = after & (rng.random(len(i)) < share)
    keep = ~after | moved
    via = (route == 1) & ~after
    u64 = lambda x, null=None: pa.array(np.asarray(x, np.uint64), pa.uint64(), mask=null)
    V, P, A = v + 1, r + 1_000_000, author
    rr = pa.table({'v_h': u64(V[i][keep]), 'author_h': u64(A[i][keep]), 't': pa.array(t[keep], pa.int64()), 'p_h': u64(P[i][keep], ~via[keep])})
    pq.write_table(rr, out / 'rr.parquet')
    pq.write_table(rr.select(['p_h', 't']).rename_columns(['via_parent_h', 'tid_us']), out / 'slim.parquet')
    is_gone = keep & via & (r[i] < N_GONE)
    pq.write_table(pa.table({'v_h': u64(V[i][is_gone]), 'author_h': u64(A[i][is_gone]), 't': pa.array(t[is_gone], pa.int64()), 'p_h': u64(P[i][is_gone])}), out / 'tv.parquet')
    last = np.zeros(n_rel, np.int64)
    np.maximum.at(last, r[i][is_gone], t[is_gone])
    g = np.flatnonzero(last > 0)
    date = last[g] if mode == 'departures' else gone_at[g]
    pq.write_table(pa.table({'p_h': u64(g + 1_000_000), 'label_us': pa.array(date, pa.int64())}), out / 'td.parquet')
    ids = np.concatenate([np.arange(N_RECV) + 1, np.arange(n_rel) + 1_000_000, author])
    cls = np.array(['alive'] * N_RECV + [('deactivated' if mode == 'departures' else 'takedown')] * N_GONE + ['alive'] * (N_STAY + n))
    pq.write_table(pa.table({'did_h': u64(ids), 'cls': pa.array(cls), 'member': pa.array(np.where(np.arange(len(ids)) < N_RECV, 1, 0), pa.int32()),
                             'fetched_us': pa.array(np.full(len(ids), END + 7 * DAY), pa.int64())}), out / 'acct.parquet')
    # the answer: what each relay that is gone would have carried in the twelve weeks after the date of the panel, and what was moved
    when = np.full(n_rel, END + 100 * WEEK)
    when[g] = date
    a = after & (t >= when[r[i]]) & (t < when[r[i]] + 12 * WEEK)
    f_cf, mv = np.bincount(i[a], minlength=n), np.bincount(i[a & moved], minlength=n)
    s = f_cf > 0
    pq.write_table(pa.table({'v_h': u64(V[s]), 'p_h': u64(P[s]), 'author_h': u64(A[s]), 'would_have': pa.array(f_cf[s]), 'moved': pa.array(mv[s])}), out / 'truth.parquet')
    (out / 'truth.json').write_text(json.dumps({'rerouted': share, 'mode': mode, 'seed': seed}))
    print(f'simulated: {int(keep.sum()):,} reposts, {N_RECV:,} receivers, {N_GONE} relays that go, {N_STAY} that stay, rerouted share {share}')


if __name__ == '__main__':
    main()
