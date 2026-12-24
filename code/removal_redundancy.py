"""Was the post already there by another route? Redundancy of what a relay carried, post by post.

A receiver loses what the relay carried and hardly gets it another way. Either there was no other way, or there was one
and it is not used. For a sample of the reposts made through the relay before it went, this script looks up, at the
moment of the repost:
  direct   the receiver already followed the author of the post;
  other    another account that the receiver already followed had already reposted the same post (at any time before, or in the last 24 hours).
The same for a control relay of the same receiver that stays. The shares are given for the authors that the panel follows, which are the ones
whose loss is measured. The sample also has authors that the panel leaves out (they disappeared, or also came through another account that
disappeared); for them other routes are more frequent by construction, and they are given apart.

Three passes over large tables, each one a step that can be run on its own:
  sample    up to K reposts per event through the treated relay (tv) and through one control (rr)
  reposts   every repost of the sampled posts (slim table, three columns)
  follows   every follow of the receivers involved
and two over what they leave:
  lookup    for each sampled repost, which routes were open
  stats     the numbers, for the authors of the panel
What it cannot see: reposts by accounts that were not downloaded or that later vanished, and follows undone before the
download. So the shares are lower bounds; they are also given for receivers whose followed accounts are mostly downloaded.

  python removal_redundancy.py <experiment>=<directory of its panel>[,...] <step>[,<step>]        Output: results/redundancy.json
"""
import glob
import json
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from removal_matched import CLASSES, Pairs, q  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
WORKS = [x.split('=', 1) for x in (sys.argv[1] if len(sys.argv) > 1 else f'takedowns={MAIN / "takedowns"},departures={MAIN / "departures"}').split(',')]
STEPS = (sys.argv[2] if len(sys.argv) > 2 else 'stats').split(',')
TV = {'takedowns': MAIN / 'tv.parquet', 'departures': MAIN / 'exits/tv.parquet'}
RED_DIR = Path(os.environ.get('REMOVAL_RED', MAIN / 'redundancy'))
SLIM = Path(os.environ.get('REMOVAL_SLIM', MAIN / 'slim/reposts_slim.parquet'))
FOLLOWS = os.environ.get('REMOVAL_FOLLOWS', str(HERE / 'input/follows/*.parquet'))
RR = [x for x in os.environ.get('REMOVAL_RR', f"{MAIN / 'rr.parquet'},{MAIN / 'exits/rr_new.parquet'}").split(',') if Path(x).exists()]
OUT = Path(os.environ.get('REMOVAL_AGG', HERE / 'results'))
B = 2000
K = 4
W, HOUR = 7 * 86400 * 1_000_000, 3600 * 1_000_000


def connect():
    con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 2)), 'memory_limit': os.environ.get('REMOVAL_MEM', '5GB'),
                                 'temp_directory': str(RED_DIR / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    return con


def sample(say):
    con = connect()
    con.execute('CREATE TABLE smp (exp VARCHAR, eid BIGINT, kind VARCHAR, v_h UBIGINT, p_h UBIGINT, ih UBIGINT, author_h UBIGINT, t BIGINT, t_ev BIGINT)')
    con.execute('CREATE TABLE ctl (exp VARCHAR, eid BIGINT, v_h UBIGINT, p_h UBIGINT, t_ev BIGINT)')
    for name, w in WORKS:
        w = Path(w)
        con.execute(f"CREATE OR REPLACE TABLE ev AS SELECT eid, kind, teid, v_h, p_h, t_ev, n_def FROM read_parquet('{w / 'events.parquet'}') WHERE n_keep > 0 AND n_pre >= 1")
        con.execute(f"""INSERT INTO smp SELECT '{name}', eid, 'T', v_h, p_h, ih, author_h, t, t_ev FROM
                          (SELECT e.eid, e.v_h, e.p_h, x.ih, x.author_h, x.t, e.t_ev,
                                  row_number() OVER (PARTITION BY e.eid ORDER BY hash(x.ih, 7)) AS k
                           FROM read_parquet('{TV[name]}') x JOIN ev e ON e.kind = 'T' AND x.v_h = e.v_h AND x.p_h = e.p_h
                           WHERE x.t >= e.t_ev - {26 * W} AND x.t < e.t_ev AND x.author_h <> e.v_h) WHERE k <= {K}""")
        # one alive control per treated event: the one with the closest number of reposts in the definition window
        con.execute(f"""INSERT INTO ctl SELECT '{name}', a.eid, a.v_h, a.p_h, a.t_ev FROM ev a JOIN ev t ON a.kind = 'A' AND t.kind = 'T' AND t.eid = a.teid
                        QUALIFY row_number() OVER (PARTITION BY a.teid ORDER BY abs(ln(a.n_def::DOUBLE / t.n_def)), a.eid) = 1""")
        say(f'{name}: treated reposts sampled {con.execute(f"SELECT count(*) FROM smp WHERE exp = {name!r}").fetchone()[0]:,}')
    con.execute(f"""INSERT INTO smp SELECT exp, eid, 'A', v_h, p_h, ih, author_h, t, t_ev FROM
                      (SELECT c.*, x.ih, x.author_h, x.t, row_number() OVER (PARTITION BY c.exp, c.eid ORDER BY hash(x.ih, 7)) AS k
                       FROM read_parquet({RR!r}) x JOIN ctl c ON x.v_h = c.v_h AND x.p_h = c.p_h
                       WHERE x.t >= c.t_ev - {26 * W} AND x.t < c.t_ev AND x.author_h <> c.v_h) WHERE k <= {K}""")
    con.execute(f"COPY (SELECT row_number() OVER () AS sid, * FROM smp) TO '{RED_DIR / 'sample.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    say('sampled reposts: ' + str(con.execute('SELECT exp, kind, count(*), count(DISTINCT ih), count(DISTINCT v_h) FROM smp GROUP BY 1, 2 ORDER BY 1, 2').fetchall()))


def reposts(say):
    con = connect()
    con.execute(f"CREATE TABLE i AS SELECT DISTINCT ih FROM read_parquet('{RED_DIR / 'sample.parquet'}')")
    say(f'posts to look up: {con.execute("SELECT count(*) FROM i").fetchone()[0]:,}')
    con.execute(f"""COPY (SELECT r.ih, r.did_h AS u_h, r.tid_us AS t FROM read_parquet('{SLIM}') r JOIN i ON i.ih = r.ih)
                    TO '{RED_DIR / 'reposts.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    say(f"reposts of those posts: {con.execute(f'''SELECT count(*) FROM read_parquet('{RED_DIR / 'reposts.parquet'}')''').fetchone()[0]:,}")


def follows(say):
    con = connect()
    con.execute(f"CREATE TABLE v AS SELECT DISTINCT v_h FROM read_parquet('{RED_DIR / 'sample.parquet'}')")
    files = sorted(glob.glob(FOLLOWS))
    (RED_DIR / 'follows').mkdir(exist_ok=True)
    say(f'receivers: {con.execute("SELECT count(*) FROM v").fetchone()[0]:,}; follow files: {len(files):,}')
    step = 200
    for i in range(0, len(files), step):
        target = RED_DIR / f'follows/part-{i // step:04d}.parquet'
        if target.exists():
            continue
        con.execute(f"""COPY (SELECT x.v_h, x.u_h, min(x.t) AS t FROM (SELECT hash(did) AS v_h, hash(subject) AS u_h, tid_us AS t
                               FROM read_parquet({files[i:i + step]!r}, union_by_name = true)) x JOIN v ON v.v_h = x.v_h GROUP BY 1, 2)
                        TO '{target.with_suffix('.tmp')}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        target.with_suffix('.tmp').rename(target)
        say(f'{min(i + step, len(files)):,} of {len(files):,} follow files')


def lookup(say):
    con = connect()
    con.execute(f"CREATE TABLE s AS SELECT * FROM read_parquet('{RED_DIR / 'sample.parquet'}')")
    con.execute(f"""CREATE TABLE f AS SELECT v_h, u_h, min(t) AS t FROM read_parquet('{RED_DIR / 'follows'}/part-*.parquet') GROUP BY 1, 2""")
    con.execute(f"""CREATE TABLE cov AS SELECT f.v_h, count(*) AS n, count(*) FILTER (WHERE a.member IN (1, 2)) AS dl FROM f
                    LEFT JOIN read_parquet('{MAIN / 'acct.parquet'}') a ON a.did_h = f.u_h GROUP BY 1""")
    say(f"follows of the receivers: {con.execute('SELECT count(*) FROM f').fetchone()[0]:,}; followed accounts that were downloaded: "
        f"{con.execute('SELECT sum(dl) / sum(n) FROM cov').fetchone()[0]:.1%}")
    con.execute(f"""CREATE TABLE alt AS SELECT s.sid, count(DISTINCT r.u_h) AS n_other, count(DISTINCT r.u_h) FILTER (WHERE r.t >= s.t - {24 * HOUR}) AS n_other_24h
                    FROM s JOIN read_parquet('{RED_DIR / 'reposts.parquet'}') r ON r.ih = s.ih AND r.t < s.t AND r.u_h <> s.v_h AND r.u_h <> s.p_h AND r.u_h <> s.author_h
                    JOIN f ON f.v_h = s.v_h AND f.u_h = r.u_h AND f.t < s.t GROUP BY 1""")
    con.execute("""CREATE TABLE z AS SELECT s.*, coalesce(alt.n_other, 0) AS n_other, coalesce(alt.n_other_24h, 0) AS n_other_24h,
                          (fa.v_h IS NOT NULL AND fa.t < s.t) AS direct, (fp.v_h IS NOT NULL AND fp.t < s.t) AS follows_relay, coalesce(cov.dl / cov.n, 0) AS covered
                   FROM s LEFT JOIN alt USING (sid) LEFT JOIN f fa ON fa.v_h = s.v_h AND fa.u_h = s.author_h LEFT JOIN f fp ON fp.v_h = s.v_h AND fp.u_h = s.p_h
                   LEFT JOIN cov ON cov.v_h = s.v_h""")
    con.execute(f"COPY z TO '{RED_DIR / 'looked_up.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")


def stats(say):
    con = connect()
    con.execute(f"CREATE TABLE z AS SELECT * FROM read_parquet('{RED_DIR / 'looked_up.parquet'}')")
    res = {}
    for name, w in WORKS:
        p = Pairs(w, 'TA')
        r = con.execute(f"""SELECT e.eid, e.kind, x.sid, z.direct, z.n_other > 0 AS other, z.n_other_24h > 0 AS other_24h, z.follows_relay, z.covered >= 0.8 AS wide
                            FROM z JOIN read_parquet('{Path(w) / 'events.parquet'}') e ON e.kind = z.kind AND e.v_h = z.v_h AND e.p_h = z.p_h AND e.t_ev = z.t_ev
                            LEFT JOIN read_parquet('{Path(w) / 'ea.parquet'}') x ON x.eid = e.eid AND x.author_h = z.author_h
                            WHERE z.exp = '{name}' AND e.n_pre >= 1 AND e.n_keep > 0""").fetchdf()
        r = {k: r[k].to_numpy() for k in r}
        rel, inside = p.relay[np.searchsorted(p.e['eid'], r['eid'])], ~np.isnan(r['sid'].astype(float))
        cls = np.full(len(rel), -1)
        cls[inside] = p.cls[np.searchsorted(p.sid, r['sid'][inside].astype(np.int64))]
        x = {k: r[k].astype(bool) for k in ('direct', 'other', 'other_24h', 'follows_relay')}
        x |= {'any_route': x['direct'] | x['other'], 'any_24h': x['direct'] | x['other_24h']}
        rng = np.random.default_rng(20261227)
        wide = r['wide'].astype(bool)
        sets = {'authors of the panel': inside, 'receivers with 80 % of their follows downloaded': inside & wide} | {c: cls == i for i, c in enumerate(CLASSES)} | \
               {'authors left out of the panel': ~inside, 'all reposts through the relay': np.ones(len(rel), bool)}
        for kind, lab in (('T', 'gone'), ('A', 'stay')):
            for label, m in sets.items():
                m = m & (r['kind'] == kind)
                if not m.any():
                    continue
                u, inv = np.unique(rel[m], return_inverse=True)
                n = np.bincount(inv).astype(float)
                k = rng.multinomial(len(u), np.full(len(u), 1 / len(u)), size=B)
                blk = {c: {'value': float(v[m].mean()), 'ci': q((k @ np.bincount(inv, weights=v[m].astype(float))) / (k @ n))} for c, v in x.items()}
                res.setdefault(name, {})[f'{kind}|{label}'] = blk | {'n': int(m.sum()), 'relays': int(len(u))}
                if label == CLASSES[0]:                             # each author once: a repost is sampled in proportion to how many the author has
                    i = np.searchsorted(p.sid, r['sid'][m].astype(np.int64))
                    w = 1 / (p.f['def'][i] + p.f['pre'][i])
                    d = np.bincount(inv, weights=w)
                    by = {c: {'value': float((v[m] * w).sum() / w.sum()), 'ci': q((k @ np.bincount(inv, weights=v[m] * w)) / (k @ d))} for c, v in x.items()}
                    res[name][f'{kind}|{label}, each author once'] = by | {'n': int(m.sum())}
                    say(f"{name} {lab} {label}, each author once: either {100 * by['any_route']['value']:.1f} {[round(100 * t, 1) for t in by['any_route']['ci']]}  in 24 h {100 * by['any_24h']['value']:.1f} {[round(100 * t, 1) for t in by['any_24h']['ci']]}")
                f = lambda c: f"{100 * blk[c]['value']:.1f} [{100 * blk[c]['ci'][0]:.1f}, {100 * blk[c]['ci'][1]:.1f}]"
                say(f"{name} {lab} {label:48s} n {int(m.sum()):7,}  follows the author {f('direct')}  another followed account {f('other')}  either {f('any_route')}  in 24 h {f('any_24h')}  follows the relay {f('follows_relay')}")
    (OUT / 'redundancy.json').write_text(json.dumps(res, indent=1))


def main():
    t0 = time.time()
    (RED_DIR / 'tmp').mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)
    for step in STEPS:
        {'sample': sample, 'reposts': reposts, 'follows': follows, 'lookup': lookup, 'stats': stats}[step](say)
        say(f'step {step} done')


if __name__ == '__main__':
    main()
