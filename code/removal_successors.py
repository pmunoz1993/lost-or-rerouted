"""Who takes the place of a relay that is gone? Accounts new to the receiver that carry the relay's sources afterwards.

Three things are asked of them:
  1. concentration: do several receivers of the same relay adopt the same new account?
  2. creation: had the new account appeared around the date of the event (from four weeks before to twelve after)?
  3. moment: in which week, counted from the date, do they first use it?
All of it against the same relays that disappear later, at placebo dates, which have the same turnover of accounts. Aggregates only: the
tables hold 64-bit hashes, and nothing here says or tries to say who runs an account.

Step «list» makes two passes over the receivers' reposts and one over the profiles; step «stats» reads the small tables it leaves in the
directory of each panel:   successors.parquet  eid, p2, n, k_src, t0, created_us
The profile's creation date is missing for many accounts. Step «first» finds the first repost each of them made in the whole table: an account
that is new to the data around the event is new, or was idle until then.

  python removal_successors.py <experiment>=<directory of its panel>[,...] <step>[,<step>]        steps: list, first, stats
  REMOVAL_RR  reposts of the receivers (one or more files, comma-separated)      Output: results/successors.json
"""
import json
import os
import sys
import time
from pathlib import Path

import duckdb
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from removal_matched import Pairs  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
WORKS = [x.split('=', 1) for x in (sys.argv[1] if len(sys.argv) > 1 else f'takedowns={MAIN / "takedowns"},departures={MAIN / "departures"}').split(',')]
STEPS = (sys.argv[2] if len(sys.argv) > 2 else 'stats').split(',')
PROFILES = os.environ.get('REMOVAL_PROFILES', str(HERE / 'input/profiles/*.parquet'))
OUT = Path(os.environ.get('REMOVAL_AGG', HERE / 'results'))
SLIM = Path(os.environ.get('REMOVAL_SLIM', MAIN / 'slim/reposts_slim.parquet'))
FIRST = Path(os.environ.get('REMOVAL_FIRST', MAIN / 'first_seen.parquet'))
RR = [x for x in os.environ.get('REMOVAL_RR', f"{MAIN / 'rr.parquet'},{MAIN / 'exits/rr_new.parquet'}").split(',') if Path(x).exists()]
W = 7 * 86400 * 1_000_000
MIN_SRC = 3                 # sources of the relay that a new account has to carry to count as a successor
B = 2000


def build(name, work, say):
    work = Path(work)
    (work / 'tmp').mkdir(parents=True, exist_ok=True)
    db = work / 'successors.duckdb'
    if db.exists():
        db.unlink()
    con = duckdb.connect(str(db), config={'threads': int(os.environ.get('REMOVAL_THREADS', 3)), 'memory_limit': os.environ.get('REMOVAL_MEM', '6GB'),
                                          'temp_directory': str(work / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    con.execute(f'CREATE VIEW rr AS SELECT v_h, author_h, t, p_h FROM read_parquet({RR!r})')
    con.execute(f"""CREATE TABLE es AS SELECT a.eid, e.v_h, e.p_h, e.t_ev, a.author_h
                    FROM read_parquet('{work / 'ea.parquet'}') a JOIN read_parquet('{work / 'events.parquet'}') e USING (eid) WHERE e.n_pre >= 1 AND e.kind IN ('T', 'L')""")
    con.execute(f"""CREATE TABLE po AS SELECT s.eid, s.v_h, s.t_ev, r.p_h AS p2, count(*) AS n, count(DISTINCT r.author_h) AS k_src
                    FROM rr r JOIN es s ON r.v_h = s.v_h AND r.author_h = s.author_h
                    WHERE r.p_h IS NOT NULL AND r.p_h <> s.p_h AND r.t >= s.t_ev AND r.t < s.t_ev + {12 * W} GROUP BY ALL""")
    say(f'{name}: accounts that carry the sources afterwards: {con.execute("SELECT count(*) FROM po").fetchone()[0]:,} event-account rows')
    con.execute('CREATE TABLE need AS SELECT DISTINCT v_h, p2 AS p_h FROM po')
    con.execute('CREATE TABLE fu AS SELECT r.v_h, r.p_h, min(r.t) AS t0 FROM rr r JOIN need n ON r.v_h = n.v_h AND r.p_h = n.p_h GROUP BY 1, 2')
    con.execute(f"""CREATE TABLE nw AS SELECT po.eid, po.p2, po.n, po.k_src, fu.t0 FROM po JOIN fu ON fu.v_h = po.v_h AND fu.p_h = po.p2
                    WHERE fu.t0 >= po.t_ev - {4 * W}""")
    say(f'{name}: of them new to the receiver: {con.execute("SELECT count(*) FROM nw").fetchone()[0]:,}; reading the creation dates')
    con.execute('CREATE TABLE who AS SELECT DISTINCT p2 FROM nw')
    con.execute(f"""CREATE TABLE cr AS SELECT x.h AS p2, min(epoch_us(try_cast(x.created_at AS TIMESTAMPTZ))) AS created_us
                    FROM (SELECT hash(did) AS h, created_at FROM read_parquet('{PROFILES}', union_by_name = true)) x JOIN who ON who.p2 = x.h GROUP BY 1""")
    con.execute(f"""COPY (SELECT nw.*, cr.created_us FROM nw LEFT JOIN cr USING (p2) ORDER BY eid)
                    TO '{work / 'successors.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    a, b = con.execute('SELECT (SELECT count(*) FROM who), (SELECT count(created_us) FROM cr)').fetchone()
    say(f'{name}: creation date known for {b:,} of {a:,} accounts')
    con.close()
    db.unlink()


def first_seen(say):
    con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 2)), 'memory_limit': os.environ.get('REMOVAL_MEM', '4GB'), 'temp_directory': str(MAIN / 'tmp')})
    con.execute('CREATE TABLE who AS ' + ' UNION '.join(f"SELECT DISTINCT p2 AS h FROM read_parquet('{Path(w) / 'successors.parquet'}')" for _, w in WORKS))
    say(f'accounts to look for: {con.execute("SELECT count(*) FROM who").fetchone()[0]:,}')
    con.execute(f"""COPY (SELECT r.did_h AS h, min(r.tid_us) AS t_first, count(*) AS n FROM read_parquet('{SLIM}') r JOIN who ON who.h = r.did_h GROUP BY 1)
                    TO '{FIRST}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    say(f"found: {con.execute(f'''SELECT count(*) FROM read_parquet('{FIRST}')''').fetchone()[0]:,}")


EDGES, SIZES = [3, 5, 10, 20, 50, 10 ** 9], ['3 to 4', '5 to 9', '10 to 19', '20 to 49', '50 or more']


def groups(p, suc, kind):
    """Receivers that share relay and date. For each group, how many of them adopt the new account that most adopt."""
    e = p.e
    ok = p.active & (p.kind == kind)
    grp, inv, size = np.unique(np.stack([e['p_h'][ok].astype(np.uint64), e['t_ev'][ok].astype(np.uint64)], 1), axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    gid = np.full(p.n, -1)
    gid[np.flatnonzero(ok)] = inv
    mine = gid[suc['pos']] >= 0
    g, a = gid[suc['pos'][mine]], suc['p2'][mine]
    pair, pinv, cnt = np.unique(np.stack([g.astype(np.uint64), a], 1), axis=0, return_inverse=True, return_counts=True)
    pinv = pinv.ravel()
    near = np.zeros(len(pair), bool)
    np.logical_or.at(near, pinv, suc['created_near'][mine])
    best, best_near = np.zeros(len(grp), np.int64), np.zeros(len(grp), np.int64)
    np.maximum.at(best, pair[:, 0].astype(np.int64), cnt)
    np.maximum.at(best_near, pair[near, 0].astype(np.int64), cnt[near])
    # first uses of the accounts that two or more receivers of the group adopt, by week
    w = np.floor(suc['t_rel'][mine]).astype(int) + 4
    s = (cnt[pinv] >= 2) & (w >= 0) & (w < 16)
    use = np.zeros((len(grp), 16))
    np.add.at(use, (g[s], w[s]), 1)
    src = np.bincount(inv, weights=np.minimum(e['n_keep'][ok], 100).astype(float), minlength=len(grp)) / size
    cell = np.where(size >= 3, (np.digitize(size, EDGES) - 1) * 4 + np.digitize(src, [10, 15, 25]), -1)              # receivers and authors per pair
    return dict(size=size, best=best, best_near=best_near, use=use, cell=cell, relay=grp[:, 0], t=grp[:, 1].astype(np.int64))


def against_placebo(t, l, cols, rng, keep_t=None, keep_l=None):
    """Means of cols over the relays that go and over placebo groups reweighted to their mix of cells; relays drawn once for both sides."""
    keep_t, keep_l = (x['cell'] >= 0 if k is None else k & (x['cell'] >= 0) for x, k in ((t, keep_t), (l, keep_l)))
    u = np.union1d(t['relay'][keep_t], l['relay'][keep_l])
    nc = 4 * len(SIZES)
    k = np.concatenate([np.ones((1, len(u))), rng.multinomial(len(u), np.full(len(u), 1 / len(u)), size=B)])
    side = []
    for x, kp, col in ((t, keep_t, cols[0]), (l, keep_l, cols[1])):
        v = col[kp].reshape(kp.sum(), -1).astype(float)
        z = np.zeros((len(u), nc, 1 + v.shape[1]))
        np.add.at(z, (np.searchsorted(u, x['relay'][kp]), x['cell'][kp]), np.concatenate([np.ones((len(v), 1)), v], 1))
        side.append((k @ z.reshape(len(u), -1)).reshape(B + 1, nc, -1))
    a, b = side
    with np.errstate(divide='ignore', invalid='ignore'):
        w = a[:, :, 0] * (b[:, :, 0] > 0)
        gone = (a[:, :, 1:] * (b[:, :, :1] > 0)).sum(1) / w.sum(1)[:, None]
        plac = np.nansum(w[:, :, None] * b[:, :, 1:] / b[:, :, :1], axis=1) / w.sum(1)[:, None]
    return gone, plac, int(w[0].sum()), int(b[0, a[0, :, 0] > 0, 0].sum())


def stats(name, work, say):
    p = Pairs(work, 'T')
    e = p.e
    # age of the account: its creation date, or the first repost it ever made in the data, whichever is known (the earlier of the two)
    fs = f"read_parquet('{FIRST}')" if FIRST.exists() else '(SELECT NULL::UBIGINT AS h, NULL::BIGINT AS t_first)'
    r = p.con.execute(f"""SELECT s.eid, s.p2, s.t0, coalesce(least(s.created_us, f.t_first), -1) AS created_us FROM read_parquet('{Path(work) / 'successors.parquet'}') s
                          LEFT JOIN {fs} f ON f.h = s.p2 WHERE s.k_src >= {MIN_SRC}""").fetchnumpy()
    r = {k: np.asarray(v) for k, v in r.items()}
    pos = np.searchsorted(e['eid'], r['eid'])
    rel = (r['created_us'] - e['t_ev'][pos]) / W
    suc = dict(pos=pos, p2=r['p2'].astype(np.uint64), t_rel=(r['t0'] - e['t_ev'][pos]) / W, created_near=(r['created_us'] > 0) & (rel >= -4) & (rel < 12))
    t, l = groups(p, suc, 'T'), groups(p, suc, 'L')
    rng, res = np.random.default_rng(20261225), {'min_sources': MIN_SRC, 'accounts_with_known_age': float((r['created_us'] > 0).mean())}
    ci = lambda x: [float(v) for v in np.nanpercentile(x[1:], [2.5, 97.5])]
    thirds = np.quantile(t['t'][t['cell'] >= 0], [1 / 3, 2 / 3])
    parts = {'all': (None, None)} | {f'third {i + 1}': (np.digitize(t['t'], thirds) == i, np.digitize(l['t'], thirds) == i) for i in range(3)}
    for need, label in ((2, 'two or more receivers adopt the same new account'), (3, 'three or more')):
        res[label] = {}
        for part, (kt, kl) in parts.items():
            for col, tag in (('best', ''), ('best_near', '_created_near')):
                a, b, nt, nl = against_placebo(t, l, (t[col] >= need, l[col] >= need), rng, kt, kl)
                v = {'share_gone': float(a[0, 0]), 'share_placebo': float(b[0, 0]), 'diff': float(a[0, 0] - b[0, 0]), 'diff_ci': ci((a - b)[:, 0]),
                     'ratio': float(a[0, 0] / b[0, 0]) if b[0, 0] else None, 'relays_gone': nt, 'placebo_groups': nl}
                res[label][part + tag] = v
                say(f"{name}: {label}{' (created around the date)' if tag else ''}, {part}: gone {v['share_gone']:.3f} placebo {v['share_placebo']:.3f} "
                    f"diff {v['diff']:+.3f} [{v['diff_ci'][0]:+.3f}, {v['diff_ci'][1]:+.3f}]  relays {nt:,} placebo groups {nl:,}")
        res[label]['by_number_of_receivers'] = {s: {'relays_gone': int((m := t['cell'] // 4 == i).sum()), 'share_gone': float((t['best'][m] >= need).mean()) if m.any() else None,
                                                    'placebo_groups': int((n := l['cell'] // 4 == i).sum()), 'share_placebo': float((l['best'][n] >= need).mean()) if n.any() else None}
                                                for i, s in enumerate(SIZES)}
    a, b, _, _ = against_placebo(t, l, (t['use'], l['use']), rng)
    band = lambda x: [(100 * v).tolist() for v in np.nanpercentile(x[1:], [2.5, 97.5], axis=0)]
    res['first_use_of_shared'] = {'weeks': list(range(-4, 12)), 'gone': (100 * a[0]).tolist(), 'gone_ci': band(a), 'placebo': (100 * b[0]).tolist(), 'placebo_ci': band(b)}
    say(f"{name}: first uses of shared new accounts per 100 relays, by week from -4: gone {' '.join(f'{100 * v:.1f}' for v in a[0])} | placebo {' '.join(f'{100 * v:.1f}' for v in b[0])}")
    return res


def main():
    t0 = time.time()

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    if 'list' in STEPS:
        for name, work in WORKS:
            build(name, work, say)
    if 'first' in STEPS:
        first_seen(say)
    if 'stats' in STEPS:
        (OUT / 'successors.json').write_text(json.dumps({name: stats(name, work, say) for name, work in WORKS}, indent=1))


if __name__ == '__main__':
    main()
