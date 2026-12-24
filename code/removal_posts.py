"""How much the sources publish around the event: is a drop in what arrives from them a drop in what they post?

If a relay and its sources fade together (the same community leaving, or one person with two accounts), the flow from
the sources falls by every route for a reason that has nothing to do with routes, and on the receiver side it would hide
rerouting. The sources' own posts tell the two apart.

Step «scan»: one pass over three columns of the posts, in batches of files; posts per day of every source that appears in the
panels.   Output: <main>/source_days/part-*.parquet  h, day, n, n_root
Step «windows»: for each event and source, posts in the definition window, the four weeks before and the twelve after.
Output, in each directory: eposts.parquet (if it has ea.parquet: eid, author_h, m_def, m_pre, m_post and the same for root posts r_*) and
src_posts.parquet (if it has src_events.parquet: eid, w, n, n_root: weekly).

  python removal_posts.py <directory>[,<directory>...] <step>[,<step>]        steps: scan, windows
"""
import glob
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
WORKS = [(Path(x).name, x) for x in (sys.argv[1] if len(sys.argv) > 1 else f"{MAIN / 'takedowns'},{MAIN / 'departures'},{MAIN},{MAIN / 'exits'}").split(',')]
POSTS = os.environ.get('REMOVAL_POSTS', str(HERE / 'input/posts/*.parquet'))
STEPS = (sys.argv[2] if len(sys.argv) > 2 else 'windows').split(',')
DAY = 86400 * 1_000_000
T_FROM, T_TO = 1748736000000000 - 40 * DAY, 1792022400000000 + DAY      # 2025-06-01 minus 40 days, 2026-10-15 plus one
BATCH = 120


def scan(out, say):
    out.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 2)), 'memory_limit': os.environ.get('REMOVAL_MEM', '3GB'),
                                 'temp_directory': str(out.parent / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    parts = []
    for _, w in WORKS:
        parts += [f"SELECT DISTINCT author_h AS h FROM read_parquet('{Path(w) / f}')" for f in ('ea.parquet', 'src_events.parquet') if (Path(w) / f).exists()]
    con.execute('CREATE TABLE srcs AS ' + ' UNION '.join(parts))
    say(f'sources: {con.execute("SELECT count(*) FROM srcs").fetchone()[0]:,}')
    files = sorted(glob.glob(POSTS))
    for i in range(0, len(files), BATCH):
        target = out / f'part-{i // BATCH:04d}.parquet'
        if target.exists():
            continue
        tmp = target.with_suffix('.tmp')
        con.execute(f"""COPY (SELECT x.h, x.day, count(*) AS n, count(*) FILTER (WHERE x.root) AS n_root FROM
                               (SELECT hash(did) AS h, CAST(tid_us // {DAY} AS INTEGER) AS day, reply_to_did IS NULL AS root
                                FROM read_parquet({files[i:i + BATCH]!r}, union_by_name = true) WHERE tid_us >= {T_FROM} AND tid_us < {T_TO}) x
                               JOIN srcs ON srcs.h = x.h GROUP BY 1, 2)
                        TO '{tmp}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        tmp.rename(target)
        if (i // BATCH) % 5 == 0:
            say(f'{min(i + BATCH, len(files))} of {len(files)} files')
    n = con.execute(f"SELECT count(*), sum(n), sum(n_root), count(DISTINCT h) FROM read_parquet('{out}/part-*.parquet')").fetchone()
    say(f'source-days {n[0]:,}; posts {int(n[1]):,} (root {int(n[2]):,}); sources with posts {n[3]:,}')


class Days:
    """Cumulative posts per source and day, for fast window sums."""
    def __init__(self, out):
        con = duckdb.connect(config={'threads': 2, 'memory_limit': '3GB', 'temp_directory': str(Path(out).parent / 'tmp')})
        r = con.execute(f"SELECT h, day, sum(n)::INTEGER AS n, sum(n_root)::INTEGER AS n_root FROM read_parquet('{out}/part-*.parquet') GROUP BY 1, 2 ORDER BY 1, 2").fetchnumpy()
        con.close()
        h = np.asarray(r.pop('h'))
        first = np.flatnonzero(np.concatenate([[True], h[1:] != h[:-1]]))
        self.u = h[first].copy()
        size = np.diff(np.append(first, len(h)))
        del h
        self.base = 20000                                                 # days before this never appear
        self.key = np.repeat(np.arange(len(self.u), dtype=np.int64) * 2000, size)
        self.key += np.asarray(r.pop('day')).astype(np.int64) - self.base
        self.cum = {}
        for k in ('n', 'n_root'):
            c = np.zeros(len(self.key) + 1, np.int64)
            np.cumsum(np.asarray(r.pop(k)), dtype=np.int64, out=c[1:])
            self.cum[k] = c

    def upto(self, acc, day, col):
        """Posts of source index acc on days before `day`."""
        return self.cum[col][np.searchsorted(self.key, acc * 2000 + np.clip(day - self.base, 0, 1999))]

    def index(self, h):
        i = np.minimum(np.searchsorted(self.u, h), len(self.u) - 1)
        return i, self.u[i] == h


def windows(out, say):
    d = Days(out)
    say(f'sources with posts: {len(d.u):,}')
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '3GB'})
    for name, w in WORKS:
        w = Path(w)
        if (w / 'ea.parquet').exists():
            r = con.execute(f"""SELECT a.eid, a.author_h, e.t_ev FROM read_parquet('{w / 'ea.parquet'}') a JOIN read_parquet('{w / 'events.parquet'}') e USING (eid)
                                WHERE e.n_pre >= 1""").fetchnumpy()
            i, ok = d.index(np.asarray(r['author_h']))
            day = np.round(np.asarray(r['t_ev']) / DAY).astype(np.int64)      # the date of the event to the nearest midnight UTC
            cols = {'eid': r['eid'], 'author_h': r['author_h'], 'known': ok}      # known: the source's repository was downloaded
            for col, tag in (('n', 'm'), ('n_root', 'r')):
                c = [np.where(ok, d.upto(i, day + k, col), 0) for k in (-182, -28, 0, 84)]
                cols |= {f'{tag}_def': c[1] - c[0], f'{tag}_pre': c[2] - c[1], f'{tag}_post': c[3] - c[2]}
            pq.write_table(pa.table({k: pa.array(v) for k, v in cols.items()}), w / 'eposts.parquet', compression='zstd')
            say(f"{name}: {len(i):,} event-source rows; posts of the source known in {ok.mean():.1%}; of those, none in 38 weeks: "
                f"{np.mean((cols['m_def'] + cols['m_pre'] + cols['m_post'])[ok] == 0):.2%}")
        se = w / 'src_events.parquet'
        if se.exists():
            r = con.execute(f"SELECT eid, author_h, t_ev FROM read_parquet('{se}') ORDER BY eid").fetchnumpy()
            i, ok = d.index(np.asarray(r['author_h']))
            day = np.round(np.asarray(r['t_ev']) / DAY).astype(np.int64)
            weeks = np.arange(-26, 12)
            acc = np.stack([np.stack([np.where(ok, d.upto(i, day + 7 * k, col), 0) for k in range(-26, 13)], 1) for col in ('n', 'n_root')])
            wk = np.diff(acc, axis=2)
            wk, eid = wk[:, ok], np.asarray(r['eid'])[ok]                 # only the events whose source was downloaded
            pq.write_table(pa.table({'eid': pa.array(np.repeat(eid, len(weeks))), 'w': pa.array(np.tile(weeks, len(eid)).astype(np.int32)),
                                     'n': pa.array(wk[0].ravel()), 'n_root': pa.array(wk[1].ravel())}), w / 'src_posts.parquet', compression='zstd')
            say(f'{name}: source side, {len(i):,} events; sources with posts in the table {ok.mean():.1%}')


def main():
    t0 = time.time()

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)
    out = Path(os.environ.get('REMOVAL_DAYS', MAIN / 'source_days'))
    if 'scan' in STEPS:
        scan(out, say)
    if 'windows' in STEPS:
        windows(out, say)
    say('done')


if __name__ == '__main__':
    main()
