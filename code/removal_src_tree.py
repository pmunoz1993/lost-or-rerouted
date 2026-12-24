"""Source side: everything that hung from the relay, not only the reposts made directly through it.

If B reposts a post through the relay and C reposts it through B, C's repost is recorded as «through another account»,
but without the relay it would not have happened by that path. The share of a source's reach that a relay carries is
therefore its whole subtree in the repost tree of each post, which the `via` field gives.

For every (source, relay) pair of the source-side panel and every post of the source, the reposts are split in: made
through the relay (depth 1), further down its subtree (depth 2 or more), and the rest. Reads sr.parquet.
Output: <work>/src_tree.parquet   eid, w, direct, down   (weekly counts, same weeks as src_pan)

  REMOVAL_WORKS   name=dir[,name=dir]
"""
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
WORKS = [x.split('=', 1) for x in os.environ.get('REMOVAL_WORKS', f'takedowns={MAIN},departures={MAIN / "exits"}').split(',') if x]
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))
W = 7 * 86400 * 1_000_000


def main():
    t0 = time.time()
    res = {}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)
    for name, work in WORKS:
        work = Path(work)
        (work / 'tmp').mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 3)), 'memory_limit': os.environ.get('REMOVAL_MEM', '5GB'),
                                     'temp_directory': str(work / 'tmp')})
        con.execute('SET preserve_insertion_order = false')
        con.execute(f"CREATE TABLE s AS SELECT row_number() OVER () AS rid, v_h, ih, author_h, t, p_h FROM read_parquet('{work / 'sr.parquet'}')")
        con.execute(f"CREATE TABLE ev AS SELECT eid, author_h, p_h, t_ev FROM read_parquet('{work / 'src_events.parquet'}')")
        con.execute('CREATE TABLE pairs AS SELECT row_number() OVER () AS pid, author_h, p_h FROM (SELECT DISTINCT author_h, p_h FROM ev)')
        # the repost each repost was made through (an account that reposted a post twice counts with its first one)
        con.execute("""CREATE TABLE child AS SELECT c.rid, p.rid AS parent FROM s c
                       JOIN (SELECT ih, v_h, min(rid) AS rid FROM s GROUP BY 1, 2) p ON p.ih = c.ih AND p.v_h = c.p_h
                       WHERE c.p_h IS NOT NULL AND c.p_h <> c.v_h""")
        a, b, c = con.execute('SELECT (SELECT count(*) FROM s), (SELECT count(p_h) FROM s), (SELECT count(*) FROM child)').fetchone()
        say(f'{name}: reposts {a:,}, with via {b:,}, whose parent repost is in the data {c:,} ({c / b:.1%})')
        con.execute("""CREATE TABLE d AS SELECT pairs.pid, s.rid, 1 AS depth FROM s JOIN pairs ON s.author_h = pairs.author_h AND s.p_h = pairs.p_h
                       WHERE s.v_h <> pairs.p_h""")
        sizes = [con.execute('SELECT count(*) FROM d').fetchone()[0]]
        depth = 1
        while sizes[-1] and depth < 60:
            depth += 1
            con.execute(f"""INSERT INTO d SELECT DISTINCT d.pid, c.rid, {depth} FROM d JOIN child c ON c.parent = d.rid JOIN s ON s.rid = c.rid
                            JOIN pairs ON pairs.pid = d.pid AND s.v_h <> pairs.p_h
                            WHERE d.depth = {depth - 1} AND NOT EXISTS (SELECT 1 FROM d z WHERE z.pid = d.pid AND z.rid = c.rid)""")
            sizes.append(con.execute(f'SELECT count(*) FROM d WHERE depth = {depth}').fetchone()[0])
        say(f'{name}: reposts in the subtrees by depth: {sizes[:8]}{" ..." if len(sizes) > 8 else ""}')
        con.execute(f"""COPY (SELECT e.eid, CAST(floor((s.t - e.t_ev) / {float(W)}) AS INTEGER) AS w,
                                     count(*) FILTER (WHERE d.depth = 1) AS direct, count(*) FILTER (WHERE d.depth > 1) AS down
                              FROM ev e JOIN pairs ON pairs.author_h = e.author_h AND pairs.p_h = e.p_h JOIN d ON d.pid = pairs.pid JOIN s ON s.rid = d.rid
                              WHERE s.t >= e.t_ev - {26 * W} AND s.t < e.t_ev + {12 * W} GROUP BY 1, 2)
                        TO '{work / 'src_tree.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        # the direct part has to be the route «through the relay» of the panel, repost by repost
        x, y, bad = con.execute(f"""SELECT sum(a.n), sum(b.direct), count(*) FILTER (WHERE coalesce(a.n, 0) <> coalesce(b.direct, 0))
                                    FROM (SELECT eid, w, n FROM read_parquet('{work / 'src_pan.parquet'}') WHERE route = 1 AND w >= -26 AND w < 12) a
                                    FULL JOIN (SELECT * FROM read_parquet('{work / 'src_tree.parquet'}') WHERE direct > 0) b USING (eid, w)""").fetchone()
        res[name] = {'reposts': a, 'with_via': b, 'parent_in_data': c, 'by_depth': sizes, 'direct_in_panel': int(x or 0), 'direct_in_tree': int(y or 0), 'cells_that_differ': bad}
        say(f'{name}: direct reposts in the panel {int(x or 0):,}, in the tree {int(y or 0):,}, cells that differ {bad:,}')
        con.close()
    (OUT / 'src_tree.json').write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    main()
