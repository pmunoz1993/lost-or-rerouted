"""Follows between the receivers and the sources of the removal panels.

Did the receiver follow the source before the relay went (so that the source's posts reached it without the relay)?
Did it start to follow it afterwards (the slow way of getting the source back)?

Step «scan»: one pass over the follows (did, subject, tid_us), keeping those that go from a receiver of any panel to a source of any panel.
Output: <main>/follows_recv.parquet  v_h, u_h, t (first one).
Step «join»: in the directory of each panel, ef.parquet  eid, author_h, t_follow  (kept sources that the receiver follows).

Limits: a repository only holds the follows that still existed when it was downloaded, so a follow that was undone
before the download is not seen (the receiver counts as not following); the date is that of the record (its TID).

  python removal_follows.py <directory>[,<directory>...] <step>[,<step>]        steps: scan, join
"""
import json
import os
import sys
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
FOLLOWS = os.environ.get('REMOVAL_FOLLOWS', str(HERE / 'input/follows'))
WORKS = [(Path(x).name, x) for x in (sys.argv[1] if len(sys.argv) > 1 else f"{MAIN / 'takedowns'},{MAIN / 'departures'}").split(',')]
STEPS = (sys.argv[2] if len(sys.argv) > 2 else 'scan,join').split(',')
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))


def main():
    (MAIN / 'tmp').mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 2)), 'memory_limit': os.environ.get('REMOVAL_MEM', '4GB'),
                                 'temp_directory': str(MAIN / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    res = {}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)

    target = MAIN / 'follows_recv.parquet'
    if 'scan' in STEPS:
        ev = ' UNION '.join(f"SELECT DISTINCT v_h AS h FROM read_parquet('{Path(w) / 'events.parquet'}')" for _, w in WORKS)
        ea = ' UNION '.join(f"SELECT DISTINCT author_h AS h FROM read_parquet('{Path(w) / 'ea.parquet'}')" for _, w in WORKS)
        con.execute(f'CREATE TABLE recv AS {ev}')
        con.execute(f'CREATE TABLE srcs AS {ea}')
        res['receivers'], res['sources'] = (con.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('recv', 'srcs'))
        say(f'receivers {res["receivers"]:,}, sources {res["sources"]:,}; scanning the follows')
        con.execute(f"""COPY (SELECT x.v_h, x.u_h, min(x.t) AS t FROM
                               (SELECT hash(did) AS v_h, hash(subject) AS u_h, tid_us AS t
                                FROM read_parquet('{FOLLOWS}/*.parquet', union_by_name = true)) x
                               JOIN recv ON recv.h = x.v_h JOIN srcs ON srcs.h = x.u_h GROUP BY 1, 2)
                        TO '{target}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        res['follow_pairs'] = con.execute(f"SELECT count(*) FROM read_parquet('{target}')").fetchone()[0]
        res['receivers_with_follows'] = con.execute(f"SELECT count(DISTINCT v_h) FROM read_parquet('{target}')").fetchone()[0]
        say(f'receiver-to-source follows kept: {res["follow_pairs"]:,} (receivers with at least one: {res["receivers_with_follows"]:,})')
    if 'join' in STEPS:
        for name, w in WORKS:
            w = Path(w)
            con.execute(f"""COPY (SELECT a.eid, a.author_h, f.t AS t_follow
                                  FROM read_parquet('{w / 'ea.parquet'}') a JOIN read_parquet('{w / 'events.parquet'}') e USING (eid)
                                  JOIN read_parquet('{target}') f ON f.v_h = e.v_h AND f.u_h = a.author_h)
                            TO '{w / 'ef.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
            n, n_all = con.execute(f"""SELECT (SELECT count(*) FROM read_parquet('{w / 'ef.parquet'}')),
                                              (SELECT count(*) FROM read_parquet('{w / 'ea.parquet'}'))""").fetchone()
            res[name] = {'event_sources': n_all, 'followed_at_download': n}
            say(f'{name}: {n:,} of {n_all:,} event-source rows have a follow from the receiver to the source')
    (OUT / 'follows.json').write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    main()
