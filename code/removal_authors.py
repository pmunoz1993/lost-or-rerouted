"""The authors' side: how much reach an author loses when a relay that amplified them disappears. Exploratory: few relays, heavy tails.

Unit: an event = (author a, relay p, date T), from removal_src_panel.py. In the definition window, 26 to 4 weeks before T, at least ten reposts of
the author's posts were made through the relay and they were 5 % or more of all the reposts the author received. Reach = reposts of the author's
posts by the accounts of the crawl. What hung from the relay = reposts made through it, and those made further down, through someone who had
reposted from it (removal_src_tree.py).

Controls: authors with the same dependence on a relay, the same reach and the same half-year, whose relay stays (A) or disappears at least 16
weeks later (L), reweighted to the treated mix.
Supply: g, how the author's own posts per week moved from the four weeks before to the twelve after (one post added on each side, at most CAP).
«At constant supply» = in units of the flow before times g.

Two estimates of the same thing, which need not agree:
  equal     each author counts once: reach after in units of their own reach before at constant supply, winsorized at WIN. Authors with fewer than
            MIN_PRE reposts in the four weeks before are left out, because the unit would be too small.
  weighted  ratio of sums, no limit on any author: a few very large ones decide it.
Departures: the last transmission of each relay is taken out (the date is that transmission), and the relay has to have ten or more transmissions
of other authors in the 28 days before the date, in T and in L.

  python removal_authors.py <experiment> <directory with src_events, src_pan, src_posts, src_tree, tv> [departures]     Output: results/authors_<experiment>.json
"""
import json
import os
import sys
from pathlib import Path

import duckdb
import numpy as np

HERE = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get('REMOVAL_AGG', HERE / 'results'))
W0, W1 = -26, 12
PRE, POST = slice(-4 - W0, -W0), slice(-W0, W1 - W0)
DAY, W = 86400 * 1_000_000, 7 * 86400 * 1_000_000
B, CAP, WIN, MIN_PRE, LATE = 2000, 3.0, 3.0, 8, 10
SHARE, SIZE = [0.05, 0.10, 0.20, 0.40], [0, 50, 200, 1000]


def q(x):
    return [float(v) for v in np.nanpercentile(x, [2.5, 97.5])]


class Authors:
    def __init__(self, work, dated_by_last_use):
        con = duckdb.connect(config={'threads': 2, 'memory_limit': '3GB'})
        w = Path(work)
        e = con.execute(f"""SELECT eid, kind, author_h, p_h, t_ev, month, n_def, ar_pre, share FROM read_parquet('{w / 'src_events.parquet'}') ORDER BY eid""").fetchnumpy()
        self.e = {k: np.asarray(v) for k, v in e.items()}
        self.n, self.kind = len(self.e['eid']), self.e['kind'].astype(str)
        at = lambda eid: np.searchsorted(self.e['eid'], np.asarray(eid))
        r = con.execute(f"SELECT eid, w, route, n FROM read_parquet('{w / 'src_pan.parquet'}') WHERE w >= {W0} AND w < {W1}").fetchnumpy()
        route = np.zeros((3, self.n, W1 - W0))
        route[r['route'], at(r['eid']), r['w'] - W0] = r['n']
        r = con.execute(f"SELECT eid, w, n_root FROM read_parquet('{w / 'src_posts.parquet'}') WHERE w >= {W0} AND w < {W1}").fetchnumpy()
        self.posts = np.zeros((self.n, W1 - W0))
        self.posts[at(r['eid']), r['w'] - W0] = r['n_root']
        self.known = np.isin(self.e['eid'], np.unique(r['eid']))
        r = con.execute(f"SELECT eid, w, down FROM read_parquet('{w / 'src_tree.parquet'}') WHERE w >= {W0} AND w < {W1}").fetchnumpy()
        down = np.zeros((self.n, W1 - W0))
        down[at(r['eid']), r['w'] - W0] = r['down']
        self.ok = np.ones(self.n, bool)
        if dated_by_last_use:
            r = con.execute(f"""SELECT e.eid FROM read_parquet('{w / 'src_events.parquet'}') e
                                JOIN (SELECT p_h, arg_max(author_h, t) AS author_h FROM read_parquet('{w / 'tv.parquet'}') GROUP BY 1) l ON l.p_h = e.p_h AND l.author_h = e.author_h
                                WHERE e.kind = 'T'""").fetchnumpy()
            i = at(r['eid'])
            route[1, i, -1 - W0] = np.maximum(route[1, i, -1 - W0] - 1, 0)
            r = con.execute(f"""SELECT e.eid, count(*) AS n FROM read_parquet('{w / 'src_events.parquet'}') e JOIN read_parquet('{w / 'tv.parquet'}') x ON x.p_h = e.p_h
                                WHERE e.kind IN ('T', 'L') AND x.t >= e.t_ev - {28 * DAY} AND x.t < e.t_ev AND x.author_h <> e.author_h GROUP BY 1""").fetchnumpy()
            late = np.zeros(self.n)
            late[at(r['eid'])] = r['n']
            self.ok = (self.kind == 'A') | (late >= LATE)
        self.direct, self.down, self.all = route[1], down, route.sum(0)
        month = self.e['month'].astype(str)
        self.keys = {'share': np.digitize(self.e['share'], SHARE), 'size': np.digitize(self.e['n_def'], SIZE), 'period': np.array([int(m[:4]) * 2 + (int(m[5:7]) > 6) for m in month])}

    def design(self, base, control, keys):
        cell = sum(self.keys[k].astype(np.int64) * 10 ** (5 * i) for i, k in enumerate(keys))
        cells, inv = np.unique(cell, return_inverse=True)
        t, c = base & (self.kind == 'T'), base & (self.kind == control)
        nt, nc = np.bincount(inv[t], minlength=len(cells)), np.bincount(inv[c], minlength=len(cells))
        good = (nt > 0) & (nc > 0)
        t, c = t & good[inv], c & good[inv]
        w = np.where(t, 1.0, (nt / np.maximum(nc, 1))[inv])
        u = np.unique(self.e['p_h'][t | c])                                                        # relays, drawn once for both sides
        return (t, c, w, u, dict(pairs=int(t.sum()), controls=int(c.sum()), relays=int(len(np.unique(self.e['p_h'][t]))), authors=int(len(np.unique(self.e['author_h'][t])))))

    def compare(self, base, control, keys, cols, stat, seed=20261226):
        """Sums of cols over treated and (weighted) control events, and stat of them, with a bootstrap over relays."""
        t, c, w, u, counts = self.design(base, control, keys)
        if counts['relays'] < 5:
            return None
        side = []
        for m in (t, c):
            z = np.zeros((len(u), cols.shape[1]))
            np.add.at(z, np.searchsorted(u, self.e['p_h'][m]), cols[m] * w[m][:, None])
            side.append(z)
        k = np.random.default_rng(seed).multinomial(len(u), np.full(len(u), 1 / len(u)), size=B)
        v, b = stat(side[0].sum(0), side[1].sum(0)), stat(k @ side[0], k @ side[1])
        return {x: {'value': float(v[x]), 'ci': q(b[x])} for x in v} | counts


def main():
    np.seterr(divide='ignore', invalid='ignore')
    name, work, dated = sys.argv[1], sys.argv[2], len(sys.argv) > 3
    p = Authors(work, dated)
    pre, post = p.posts[:, PRE].sum(1), p.posts[:, POST].sum(1)
    g = np.minimum(CAP, (post + 1) / (3 * pre + 1))
    sub = p.direct + p.down
    r0, r1, s0, s1 = p.all[:, PRE].sum(1), p.all[:, POST].sum(1), sub[:, PRE].sum(1), sub[:, POST].sum(1)
    hung = s0 / np.maximum(r0, 1)
    base, enough = p.ok & p.known, p.ok & p.known & (r0 >= MIN_PRE)
    res = {'events': {k: int((p.kind == k).sum()) for k in 'TLA'}, 'used': {k: int((base & (p.kind == k)).sum()) for k in 'TLA'}, 'used_with_enough_reach': {k: int((enough & (p.kind == k)).sum()) for k in 'TLA'}}
    say = lambda lab, r: print(f'{name} {lab:52s} ' + ('too few' if r is None else ' '.join(f"{k} {v['value']:.3f} [{v['ci'][0]:.3f}, {v['ci'][1]:.3f}]" if isinstance(v, dict) else f'{k} {v}' for k, v in r.items())), flush=True)

    def equal(t, c):
        m = lambda x, i: x[..., i] / x[..., 0]
        gf, go, sh = c[..., 4] / c[..., 3], c[..., 6] / c[..., 5], m(t, 7)
        return {'expected': sh * gf / (sh * gf + (1 - sh) * go), 'observed': 1 - m(t, 2) / m(c, 2), 'observed_without_supply': 1 - m(t, 1) / m(c, 1), 'supply': m(t, 8) / m(c, 8),
                'hung_before': sh, 'direct_before': m(t, 9), 'further_down_before': m(t, 10)}

    def weighted(t, c):
        ex_s, ex_r = t[..., 1] * c[..., 3] / c[..., 1], t[..., 2] * c[..., 4] / c[..., 2]                # subtree and rest at constant supply, each moving as in the controls
        return {'expected': ex_s / (ex_s + ex_r), 'observed': 1 - (t[..., 3] + t[..., 4]) / (ex_s + ex_r), 'rest_at_constant_supply': t[..., 4] / ex_r}
    for win in (WIN, 6.0):
        raw, adj = np.minimum(win, r1 / (3 * r0)), np.minimum(win, r1 / (3 * r0 * g))
        cols = np.nan_to_num(np.stack([np.ones(p.n), raw, adj, s0, s1 / 3, r0 - s0, (r1 - s1) / 3, hung, g, p.direct[:, PRE].sum(1) / np.maximum(r0, 1), p.down[:, PRE].sum(1) / np.maximum(r0, 1)], 1))
        bins = {'all': enough, 'under 5 %': enough & (hung < 0.05), '5 to 15 %': enough & (hung >= 0.05) & (hung < 0.15), '15 to 40 %': enough & (hung >= 0.15) & (hung < 0.4), '40 % or more': enough & (hung >= 0.4)}
        for lab, m in bins.items():
            for c, keys in (('A', ('size', 'period')), ('L', ('period',))):
                r = p.compare(m, c, (('share',) if lab == 'all' else ()) + keys, cols, equal)
                res[f'equal|{lab}|{c}|win{win:g}'] = r
                if r:
                    r['pairs_of_the_largest_relay'] = int(np.unique(p.e['p_h'][m & (p.kind == 'T')], return_counts=True)[1].max())
                say(f'equal {lab} {c} win {win:g}', r)
    cols = np.stack([np.ones(p.n), s0 * g, (r0 - s0) * g, s1, r1 - s1], 1)
    for c, keys in (('A', ('share', 'size', 'period')), ('L', ('share', 'period'))):
        res[f'weighted|{c}'] = p.compare(base, c, keys, cols, weighted)
        say(f'weighted {c}', res[f'weighted|{c}'])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'authors_{name}.json').write_text(json.dumps(res, indent=1))


if __name__ == '__main__':
    main()
