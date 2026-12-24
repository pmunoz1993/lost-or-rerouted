"""Results on the receivers' side. Every estimate comes from the matched estimator of removal_matched.py, on the panels of removal_panel.py.

  python removal_main.py <experiment> <directory of its panel> <part>[,<part>...]        parts that do not depend on each other can run at once
  python removal_main.py both <experiment>=<directory>,<experiment>=<directory> together   after the parts of the two experiments

  main       loss, other routes and rerouted share, for all authors and by where else they came from, against both groups of controls, and the full placebo
  weeks      flow observed over expected, week by week and in blocks of four weeks
  checks     placebos (baseline; twelve weeks with the relay still there), spillover to the relays that stay, other specifications
  periods    matched also by the period of the date, and each half of the study on its own
  net        the comparison with other relays of the receiver, corrected by how much the pairs whose relay leaves later deviate from theirs
  groups     authors with and without adult content, kinds of departure, subsets of pairs
  volume     pairs by how much the receiver reposts of these authors: few reposts, some, many
  habit      the same division crossed with how much the receiver reposts in total
  routes     by which route it comes back: no recorded intermediary, accounts already used, accounts new to the receiver
  predict    loss by the weight of the relay in the pair, against a prediction that uses no treated pair
  size       absolute loss per pair and week
  supply     the same estimates with the authors' own posting held constant (needs eposts.parquet, from removal_posts.py)
  follows    does the receiver start to follow the authors? (needs ef.parquet, from removal_follows.py)
  open       authors with another route open before the date against the rest (needs ef.parquet, and the sample of removal_redundancy.py)
  activity   everything the receiver reposts, with the relay and without it, against receivers whose relay leaves later
  together   the pairs of both experiments as one set (flows added), and intervals with the receivers that take part in both drawn once

Output: results/<experiment>_<part>.json (REMOVAL_AGG changes the directory; REMOVAL_BOOT the replicates of the main estimates).
"""
import copy
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from removal_matched import CLASSES, FINE, MAIN, SHARES, W0, Pairs, keep, kept, pooled, q, step  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get('REMOVAL_AGG', HERE / 'results'))
DRAWS = OUT / 'draws'                                          # flows and replicates, for the two experiments together
NB = int(os.environ.get('REMOVAL_BOOT', 20000))
NB2 = min(NB, 2000)                                            # replicates of the secondary estimates
ONLY = CLASSES[0]
PAIRED = [(c, s) for c in range(4) for s in range(6) if (c == 0) == (s < 2)]        # class x share of the relay: the combinations that exist
BY_CLASS, BY_SHARE = [c for c, _ in PAIRED], [s for _, s in PAIRED]
ROUTES = ['no recorded intermediary', 'accounts already used', 'accounts new to the receiver']
CORRECTED = (('T-A corrected by L-B', 'T-A', 'L-B'), ('T-L corrected by A-B', 'T-L', 'A-B'))
ADULT = [f'{ONLY}, no adult content', f'{ONLY}, adult content', 'other routes too, no adult content', 'other routes too, adult content']
TOLD = ('expected', 'observed', 'other_routes', 'rerouted', 'authors_rerouted')
T0 = time.time()


def say(*x):
    print(f'{time.time() - T0:6.0f} s ', *x, flush=True)


def line(label, b, keys=TOLD):
    f = lambda v: f"{100 * v['value']:6.1f} [{100 * v['ci'][0]:6.1f}, {100 * v['ci'][1]:6.1f}]"
    say(f'{label:58s} ' + ' '.join(f'{k} {f(b[k])}' for k in keys if k in b) + (f" n {b['authors']:,.0f}" if 'authors' in b else ''))


def value(v, b):
    return {'value': float(v), 'ci': q(b), 'sd': float(np.nanstd(b))}


def by_pairs_of_groups(p, cmp, cell, f_out, o_out, nboot, **kw):
    """One run with the authors by class and share at once; .merged(BY_CLASS, 4) and .merged(BY_SHARE, 6) give the two tables."""
    group = np.full(len(p.ev), -1)
    for i, (c, s) in enumerate(PAIRED):
        group[(p.cls == c) & (p.share == s)] = i
    return p.estimate(cmp, cell, f_out, o_out, group=group, n_groups=len(PAIRED), nboot=nboot, **kw)


def main_tables(fl, label):
    t = {'by_class': fl.merged(BY_CLASS, 4).table(CLASSES), 'by_share': fl.merged(BY_SHARE, 6).table(SHARES), 'one_value': fl.merged(BY_SHARE, 6).common()}
    line(f"{label} the same for the six groups, p {t['one_value']['p_equal']:.2f}", {'rerouted': t['one_value']})
    for g, b in list(t['by_class'].items()) + [x for x in t['by_share'].items() if x[0] != 'all']:
        line(f'{label} {g}', b)
    return t


CHANGE = 'spillover, change at the date|A-B'


def check_tables(fl, label):
    t = fl.table([ONLY, 'other authors'])
    line(label, t['all'], ('expected', 'observed', 'other_routes', 'rerouted', 'relay_left'))
    line(f'   {ONLY}', t[ONLY], ('expected', 'observed', 'rerouted', 'authors_rerouted', 'relay_left'))
    return {'all': t['all'], ONLY: t[ONLY]}


def change_tables(fl, label):
    """Relays that stay: observed over expected before the date and after it, and what changed in between."""
    level = lambda x, k: x[k + '_ob'].sum(-2) / x[k + '_cf'].sum(-2)
    out = {n: {'before': value(v[0], b[:, 0]), 'after': value(v[1], b[:, 1]), 'change': value(v[1] / v[0], b[:, 1] / b[:, 0])}
           for n, k in (('relay_left', 'F'), ('other_routes', 'O')) for v, b in ((level(fl.point, k), level(fl.boot, k)),)}
    for n, v in out.items():
        line(f'{label} relays that stay, {n}', v, ('before', 'after', 'change'))
    return out


def adult_tables(fl, label):
    t = fl.table(ADULT) | {k: v for k, v in fl.merged([0, 1, 0, 1], 2).table(['authors without adult content', 'authors with adult content']).items() if k != 'all'}
    for k in ('authors without adult content', 'authors with adult content', *ADULT[:2]):
        line(f'{label} {k}', t[k])
    return t


def net_tables(fl, label):
    """fl: corrected flows of three groups, authors who came only through the relay once, twice or more, and the others."""
    t = fl.table([*SHARES[:2], 'other authors'], keys=TOLD) | {ONLY: fl.merged([0, 0, 1], 2).table([ONLY, 'rest'], keys=TOLD)[ONLY]}
    for k in ('all', ONLY, *SHARES[:2]):
        line(f'{label} {k}', t[k])
    return t


def route_tables(fl, label):
    """fl: the three other routes as periods; authors who came only through the relay in group 0. The three excesses add up to the rerouted flow."""
    blk = {}
    for g, tot in (('all', True), (ONLY, False)):
        s = lambda x, k: x[k].sum(-2) if tot else x[k][..., 0, :]
        ex, rt = lambda x: (s(x, 'O_ob') - s(x, 'O_cf')) / s(x, 'F_cf'), lambda x: s(x, 'O_ob') / s(x, 'O_cf')
        sh = lambda x, k: s(x, k) / s(x, k).sum(-1, keepdims=True)
        v, b, r, br = ex(fl.point), ex(fl.boot), rt(fl.point), rt(fl.boot)
        blk[g] = {n: {'excess_over_relay_flow': value(v[j], b[:, j]), 'ratio_to_expected': value(r[j], br[:, j]),
                      'share_of_other_routes': float(sh(fl.point, 'O_ob')[j]), 'share_of_other_routes_expected': float(sh(fl.point, 'O_cf')[j])} for j, n in enumerate(ROUTES)}
        blk[g]['known routes together'] = {'excess_over_relay_flow': value(v[:2].sum(), b[:, :2].sum(1))}
        blk[g]['three together'] = {'excess_over_relay_flow': value(v.sum(), b.sum(1))}
        for n, x in blk[g].items():
            line(f'{label} {g}: {n}', x, ('excess_over_relay_flow', 'ratio_to_expected'))
    return blk


VOLUMES = {'': ([40, 150], ['under 40 reposts', '40 to 149', '150 or more']),
           '|six': ([20, 40, 80, 150, 400], ['under 20 reposts', '20 to 39', '40 to 79', '80 to 149', '150 to 399', '400 or more'])}


def volume_tables(fl, label, names):
    """fl: pairs by their reposts of these authors in the 26 weeks before, crossed with the authors who came only through the relay. names=None: the three groups,
    with the other routes split in three."""
    if names is None:
        return {v: route_tables(fl.merged([0 if i == 2 * g else 1 if i == 2 * g + 1 else -1 for i in range(6)], 2), f'{label} {v},') for g, v in enumerate(VOLUMES[''][1])}
    n = len(names)
    every, only = fl.merged([i // 2 for i in range(2 * n)], n), fl.merged([-1 if i % 2 else i // 2 for i in range(2 * n)], n)
    out = {'all': every.table(names), ONLY: only.table(names), 'one_value': every.common(), f'one_value, {ONLY}': only.common(), f'one_value, authors, {ONLY}': only.common('authors_rerouted'),
           'relay_flow_expected': {v: float(every.point['F_cf'][g, 0]) for g, v in enumerate(names)}}
    for g in ('all', ONLY):
        for v in names:
            if v in out[g]:
                line(f'{label} {v}, {g}', out[g][v])
    say(f"{label} the same for the {n}, p {out['one_value']['p_equal']:.3f}; {ONLY}, p {out[f'one_value, {ONLY}']['p_equal']:.3f}, counting authors {out[f'one_value, authors, {ONLY}']['p_equal']:.3f}")
    return out


OPEN = [f'{ONLY}, no route open', 'other authors, no route open', f'{ONLY}, a route open', 'other authors, a route open']


def open_tables(fl, label):
    t = fl.table(OPEN) | {k: v for k, v in fl.merged([0, 0, 1, 1], 2).table(['no route open', 'a route open']).items() if k != 'all'}
    # the difference between the two: with a route open minus without it
    for k, a, b in ((ONLY, 2, 0), ('all authors', None, None)):
        x = fl if a else fl.merged([0, 0, 1, 1], 2)
        v, bt = x.ratios(x.point), x.ratios(x.boot)
        a, b = (a, b) if a else (1, 0)
        t[f'difference, {k}'] = {'rerouted': value(v['rerouted'][a, 0] - v['rerouted'][b, 0], bt['rerouted'][:, a, 0] - bt['rerouted'][:, b, 0]),
                                 'authors_rerouted': value(v['authors_rerouted'][a] - v['authors_rerouted'][b], bt['authors_rerouted'][:, a] - bt['authors_rerouted'][:, b])}
    for k in ('a route open', 'no route open', OPEN[2], OPEN[0], f'difference, {ONLY}', 'difference, all authors'):
        line(f'{label}: {k}', t[k])
    return t


def follow_week(p):
    """Week, from the date of the pair, in which the receiver followed the author; very large if it never did."""
    r = p.con.execute(f"""SELECT x.sid, coalesce(y.t_follow, 9e18) AS t FROM read_parquet('{p.work / 'ea.parquet'}') x
                          LEFT JOIN read_parquet('{p.work / 'ef.parquet'}') y ON y.eid = x.eid AND y.author_h = x.author_h WHERE {p.which.replace('eid', 'x.eid', 1)} ORDER BY 1""").fetchnumpy()
    assert np.array_equal(np.asarray(r['sid']), p.sid)
    return (np.asarray(r['t'], float) - p.e['t_ev'][p.ev]) / (7 * 86400 * 1_000_000)


def follow_tables(fl, label):
    """fl: authors who start to follow in O, no scale; authors who came only through the relay in group 0."""
    out = {}
    for g, sel in {'all': [0, 1], ONLY: [0], 'other authors': [1]}.items():
        s = lambda x, k: x[k][..., sel, 0].sum(-1) if x[k].ndim > x['n'].ndim else x[k][..., sel].sum(-1)
        est = lambda x: {'start_to_follow': s(x, 'O_ob') / s(x, 'n'), 'in_the_controls': s(x, 'O_cf') / s(x, 'n'), 'ratio': s(x, 'O_ob') / s(x, 'O_cf')}
        v, b = est(fl.point), est(fl.boot)
        out[g] = {k: value(v[k], b[k]) for k in v} | {'authors': float(s(fl.point, 'n'))}
        line(f'{label} {g}', out[g], ('start_to_follow', 'in_the_controls', 'ratio'))
    return out


# ---------------------------------------------------------------- parts

COMPARISONS = {'A': 'T-A', 'L': 'T-L', 'placebo': 'L-B'}


def main_part(p, name):
    flows = {c: by_pairs_of_groups(p, p.comparison(cmp), p.cells(), p.f['post'], p.o['post'], NB2 if c == 'placebo' else NB) for c, cmp in COMPARISONS.items()}
    keep(DRAWS / f'main_{name}.npz', flows)
    return {c: main_tables(fl, f'{name} {COMPARISONS[c]}') for c, fl in flows.items()}


def weeks_part(p, name):
    f, o, cell = p.weekly('f'), p.weekly('d + k + n'), p.cells()
    out = {'weeks': list(range(-12, 12))}
    ix = [w - W0 for w in out['weeks']]
    blocks = {'-12 to -9': range(-12, -8), '-8 to -5': range(-8, -4), '-4 to -1': range(-4, 0), '0 to 3': range(0, 4), '4 to 7': range(4, 8), '8 to 11': range(8, 12)}
    for c in 'AL':
        cmp = p.comparison(f'T-{c}')
        cl = by_pairs_of_groups(p, cmp, cell, f[:, ix].astype(np.float64), o[:, ix].astype(np.float64), NB2, counts=False).merged(BY_CLASS, 4)
        blk = {}
        for g, (tot, i) in {'all': (True, 0), ONLY: (False, 0)}.items():
            obs, oth, exp = (cl.curve(k, tot, i) for k in ('observed', 'other_routes', 'expected'))
            pick = lambda x, k: x[k][:].sum(0) if tot else x[k][i]
            blk[g] = {'kept': [1 - v for v in obs['value']], 'kept_ci': [[1 - v for v in obs['ci'][1]], [1 - v for v in obs['ci'][0]]],
                      'if_nothing_rerouted': [1 - v for v in exp['value']], 'other_routes': oth['value'], 'other_routes_ci': oth['ci'],
                      'treated_flow': (pick(cl.point, 'F_ob') + pick(cl.point, 'O_ob')).tolist(), 'control_flow': (pick(cl.point, 'F_cf') + pick(cl.point, 'O_cf')).tolist(),
                      'treated_relay': pick(cl.point, 'F_ob').tolist(), 'control_relay': pick(cl.point, 'F_cf').tolist()}
            blk[g]['blocks'] = {}
            for b, wk in blocks.items():
                j = [out['weeks'].index(w) for w in wk]
                s = lambda x, k: (x[k].sum(-2) if tot else x[k][..., i, :])[..., j].sum(-1)
                r = lambda x: {'observed': 1 - (s(x, 'F_ob') + s(x, 'O_ob')) / (s(x, 'F_cf') + s(x, 'O_cf')), 'expected': s(x, 'F_cf') / (s(x, 'F_cf') + s(x, 'O_cf')),
                               'other_routes': s(x, 'O_ob') / s(x, 'O_cf'), 'rerouted': (s(x, 'O_ob') - s(x, 'O_cf')) / s(x, 'F_cf')}
                v, bt = r(cl.point), r(cl.boot)
                blk[g]['blocks'][b] = {k: value(v[k], bt[k]) for k in v}
                line(f'{name} T-{c} {g}, weeks {b}', blk[g]['blocks'][b])
        out[c] = blk
    return out


def recent(p):
    """Weeks since the author last reached the receiver, by the relay and by any route, seen from four weeks before the date."""
    x = p.detail(last_f='max(w) FILTER (WHERE f > 0 AND w < -4)', last_a='max(w) FILTER (WHERE w < -4)')
    r = lambda v: step(v, [-26, -17, -12, -8, -6])
    return r(x['last_f']) * 10 + r(x['last_a'])


def checks_part(p, name):
    """p has the four kinds of pair."""
    f, o, res, flows, NC = p.f, p.o, {}, {}, NB2
    cell, by_def, rec = p.cells(), p.cells(baseline=False), recent(p)
    total = np.zeros(len(p.ev), np.int64)

    def run(label, cmp_name, cell, f_out, o_out, **kw):
        cmp = p.comparison(cmp_name, kw.pop('mask', None))
        flows[label] = p.estimate(cmp, cell, f_out, o_out, group=np.where(p.cls == 0, 0, 1), n_groups=2, nboot=NC, **kw)
        res[label] = check_tables(flows[label], f'{name} {label}')
    # each pair the same, and no pair above three times its own level before the date: a burst in a pair of few reposts does not decide the mean
    level = np.bincount(p.ev, weights=f['def'] + f['pre'] + o['def'] + o['pre'], minlength=p.n) * 12 / 26
    after = np.bincount(p.ev, weights=f['post'] + o['post'], minlength=p.n)
    cut = np.minimum(1, 3 * level / np.maximum(after, 1))[p.ev]
    # 1. twelve weeks, nothing removed: pairs whose relay leaves later, at a placebo date, against other relays of the same receiver
    run('placebo, twelve weeks|L-B', 'L-B', cell, f['post'], o['post'])
    run('placebo, twelve weeks, also by week of the last repost|L-B', 'L-B', cell * 100 + rec, f['post'], o['post'])
    run('placebo, twelve weeks, matched on the definition window only|L-B', 'L-B', by_def, f['post'], o['post'], f_base=f['def'], o_base=o['def'])
    run('placebo, twelve weeks, unmatched, in units of the four weeks before|L-B', 'L-B', total, f['post'], o['post'], f_base=f['pre'], o_base=o['pre'], clip=None)
    run('placebo, twelve weeks, unmatched, in units of the 26 weeks before|L-B', 'L-B', total, f['post'], o['post'], clip=None)
    run('placebo, twelve weeks, each pair the same|L-B', 'L-B', cell, f['post'], o['post'], pair_equal=True)
    run('placebo, twelve weeks, each pair the same, bursts cut|L-B', 'L-B', cell, f['post'] * cut, o['post'] * cut, pair_equal=True)
    # 2. the four weeks before the date as outcome, matched on the weeks before them
    for c in ('T-A', 'T-L', 'L-B'):
        run(f'placebo, four weeks before|{c}', c, by_def, f['pre'], o['pre'], f_base=f['def'], o_base=o['def'])
        run(f'placebo, four weeks before, also by week of the last repost|{c}', c, by_def * 100 + rec, f['pre'], o['pre'], f_base=f['def'], o_base=o['def'])
    # 3. the relays that stay, in receivers that lost one against receivers that did not
    run('spillover|A-B', 'A-B', cell, f['post'], o['post'])
    flows[CHANGE] = p.estimate(p.comparison('A-B'), by_def, np.stack([f['pre'], f['post']], 1), np.stack([o['pre'], o['post']], 1), f_base=f['def'], o_base=o['def'], nboot=NC, counts=False)
    res[CHANGE] = change_tables(flows[CHANGE], name)
    # 4. other specifications of the main estimate
    for c in ('T-A', 'T-L'):
        run(f'main|{c}', c, cell, f['post'], o['post'])
        run(f'also by week of the last repost|{c}', c, cell * 100 + rec, f['post'], o['post'])
        run(f'finer steps|{c}', c, p.cells(FINE), f['post'], o['post'])
        run(f'without the limit on the scale|{c}', c, cell, f['post'], o['post'], clip=None)
        run(f'matched on the definition window only|{c}', c, by_def, f['post'], o['post'], f_base=f['def'], o_base=o['def'])
        run(f'unmatched, in units of the four weeks before|{c}', c, total, f['post'], o['post'], f_base=f['pre'], o_base=o['pre'], clip=None)
        run(f'unmatched, in units of the 26 weeks before|{c}', c, total, f['post'], o['post'], clip=None)
        run(f'each pair the same|{c}', c, cell, f['post'], o['post'], pair_equal=True)
        run(f'each pair the same, bursts cut|{c}', c, cell, f['post'] * cut, o['post'] * cut, pair_equal=True)
        run(f'intervals over receivers|{c}', c, cell, f['post'], o['post'], by='receiver')
    alive = ~p.gone_later | ~np.isin(p.kind, ['A', 'B'])
    run('controls still there at the crawl|T-A', 'T-A', cell, f['post'], o['post'], mask=alive)
    keep(DRAWS / f'checks_{name}.npz', flows)
    return res


def periods_part(p, name):
    """The field via was not in use before June 2025, so the definition window of the first dates is cut short, and three reposts in eight weeks are not three in
    twenty-two. Here authors are matched also by the quarter of the date, or by whether the window is whole (dates from December 2025). And each half on its own."""
    f, o, flows = p.f, p.o, {}
    quarter = np.array([(int(m[:4]) - 2025) * 4 + (int(m[5:7]) - 1) // 3 for m in p.month])
    for spec, k in (('also by quarter', quarter), ('also by whole or short window', (p.month >= '2025-12').astype(int))):
        for c in ('T-A', 'T-L', 'L-B'):
            flows[f'{spec}|{c}'] = p.estimate(p.comparison(c), p.cells() * 20 + k[p.ev], f['post'], o['post'], group=np.where(p.cls == 0, 0, 1), n_groups=2, nboot=NB2)
    for half, m in (('dates up to January 2026', p.month <= '2026-01'), ('dates from February 2026', p.month >= '2026-02')):
        for c in ('T-A', 'T-L'):
            flows[f'{half}|{c}'] = p.estimate(p.comparison(c, m if c == 'T-L' else m[p.parent]), p.cells(), f['post'], o['post'], group=np.where(p.cls == 0, 0, 1), n_groups=2, nboot=NB2)
    keep(DRAWS / f'periods_{name}.npz', flows)
    return {k: check_tables(fl, f'{name} {k}') for k, fl in flows.items()}


def net_part(p, name):
    """T against A tells what changes when a relay goes, plus whatever makes a relay that will go differ from one that stays. L against B, twelve weeks in which
    nothing goes, tells the second part. What the controls predict for T is multiplied, route by route and group by group, by observed over predicted in L.
    The same for T against L with A against B, which takes out the difference between receivers instead. Relays are drawn once for the two comparisons."""
    f, o, res, flows = p.f, p.o, {}, {}
    group, universe = np.where(p.cls == 0, np.where(p.share == 0, 0, 1), 2), np.unique(p.relay[p.active])
    three = p.detail(d='sum(d) FILTER (WHERE w >= 0)', k='sum(k) FILTER (WHERE w >= 0)', n='sum(n) FILTER (WHERE w >= 0)')
    o3, f3 = np.stack([three[k] for k in 'dkn'], 1), np.stack([f['post']] * 3, 1)
    for lab, a, b in CORRECTED:
        for spec, cell, fo, oo in (('main', p.cells(), f['post'], o['post']), ('finer steps', p.cells(FINE), f['post'], o['post']), ('by route', p.cells(), f3, o3)):
            x, y = (p.estimate(p.comparison(c), cell, fo, oo, group=group, n_groups=3, nboot=NB2, universe=universe, counts=spec != 'by route') for c in (a, b))
            fl = flows[f'{lab}|{spec}'] = x.corrected(y)
            res[f'{lab}|{spec}'] = net_tables(fl, f'{name} {lab}, {spec},') if spec != 'by route' else route_tables(fl.merged([0, 0, 1], 2), f'{name} {lab},')
    keep(DRAWS / f'net_{name}.npz', flows)
    return res


def groups_part(p, name):
    f, o, e, res, flows = p.f, p.o, p.e, {}, {}
    cell = p.cells()
    ad = np.asarray(p.con.execute(f"SELECT h FROM read_parquet('{MAIN / 'adult.parquet'}') ORDER BY 1").fetchnumpy()['h'])
    is_ad = lambda h: np.isin(h, ad)
    a_ad = is_ad(p.author)
    # by author: adult content or not, for all and for those who came only through the relay
    g = np.where(p.cls == 0, 0, 2) + a_ad
    share_ad = np.bincount(p.ev, weights=a_ad, minlength=p.n) / np.maximum(np.bincount(p.ev, minlength=p.n), 1)
    for c, cmp in COMPARISONS.items():
        fl = flows[c] = p.estimate(p.comparison(cmp), cell, f['post'], o['post'], group=g, n_groups=4, nboot=NB2)
        res[f'adult authors|{c}'] = adult_tables(fl, f'{name} {cmp}')
    keep(DRAWS / f'adult_{name}.npz', flows)
    # by pair
    acct = p.con.execute(f"SELECT did_h, any_value(cls) AS cls, max(member) AS member FROM read_parquet('{p.acct}') GROUP BY 1 ORDER BY 1").fetchnumpy()
    look = lambda h, col, none: (lambda i: np.where(acct['did_h'][i] == h, np.asarray(acct[col])[i], none))(np.minimum(np.searchsorted(acct['did_h'], h), len(acct['did_h']) - 1))
    member, state = look(e['v_h'], 'member', 0), look(e['p_h'], 'cls', '').astype(str)
    t = p.active & (p.kind == 'T')
    per_week = e['n_before'] / 26.0
    relays, inv = np.unique(p.relay, return_inverse=True)
    n_recv = np.bincount(inv[t], minlength=len(relays))[inv]
    first = np.zeros(p.n, bool)
    order = np.random.default_rng(20261224).permutation(p.n)
    for k in 'TL':
        i = order[(p.active & (p.kind == k))[order]]
        first[i[np.unique(p.receiver[i], return_index=True)[1]]] = True
    clean = e['n_other_van'] < 0.05 * np.maximum(e['n_via_before'], 1)
    subsets = {'all pairs': np.ones(p.n, bool), 'one pair per receiver': first, 'receiver reposts under 500 a week': per_week < 500, 'receiver reposts under 100 a week': per_week < 100,
               'relay with 5 or more habitual receivers': n_recv >= 5, 'relay with fewer than 5': n_recv < 5, 'no other vanished relay of weight': clean,
               'first half (to January 2026)': p.month <= '2026-01', 'second half (from February 2026)': p.month >= '2026-02',
               'receiver in the Spanish/Catalan network': member == 1, 'receiver without adult content': ~is_ad(e['v_h']), 'relay without adult content': ~is_ad(e['p_h']),
               'under 10 % of adult-content authors': share_ad < 0.1, '10 to 50 %': (share_ad >= 0.1) & (share_ad < 0.5), '50 % or more': share_ad >= 0.5,
               'deactivated by the owner': state == 'deactivated', 'deleted': state == 'not_found'}
    for s, m in subsets.items():
        for c in 'AL':
            if c == 'L' and s in ('relay with 5 or more habitual receivers', 'relay with fewer than 5'):        # defined by the treated pairs of the relay
                continue
            mask = m if c == 'L' else m[p.parent]                                                                # a control follows its pair
            cmp = p.comparison(f'T-{c}', mask)
            if cmp is None or cmp['counts']['pairs'] < 100 or cmp['counts']['relays'] < 20:
                continue
            fl = p.estimate(cmp, cell, f['post'], o['post'], group=np.where(p.cls == 0, 0, 1), n_groups=2, nboot=NB2)
            tb = fl.table([ONLY, 'other authors'])
            res[f'{s}|{c}'] = {'all': tb['all'], ONLY: tb[ONLY]}
            line(f'{name} T-{c} {s} ({cmp["counts"]["pairs"]:,})', tb['all'], ('expected', 'observed', 'rerouted'))
            line(f'{name}      {ONLY}', tb[ONLY], ('rerouted', 'authors_rerouted'))
    q_ = lambda x: [float(v) for v in np.percentile(x, [25, 50, 75])]
    res['who'] = {'pairs': int(t.sum()), 'relays': int(len(np.unique(p.relay[t]))), 'receivers': int(len(np.unique(p.receiver[t]))), 'authors': int(t[p.ev].sum()),
                  'receiver_reposts_per_week': q_(per_week[t]), 'authors_per_pair': q_(e['n_keep'][t]), 'reposts_through_relay_def': q_(e['n_def'][t]),
                  'pairs_with_receiver_in_the_network': float((member == 1)[t].mean()), 'mean_share_of_adult_authors': float(share_ad[t].mean()),
                  'relays_adult': float(is_ad(np.unique(p.relay[t])).mean()), 'pairs_by_state_of_the_relay': {s: int((state[t] == s).sum()) for s in np.unique(state[t])}}
    say(name, res['who'])
    return res


def volume_part(p, name):
    size = np.bincount(p.ev, weights=p.f['def'] + p.f['pre'] + p.o['def'] + p.o['pre'], minlength=p.n)
    flows, t, pairs = {}, p.comparison('T-A')['t'], {}
    x = p.detail(d='sum(d) FILTER (WHERE w >= 0)', k='sum(k) FILTER (WHERE w >= 0)', n='sum(n) FILTER (WHERE w >= 0)')
    for tag, (cuts, names) in VOLUMES.items():
        v = np.searchsorted(cuts, size, side='right')
        pairs |= {n: int((v[t] == i).sum()) for i, n in enumerate(names)}
        for c in ('T-A', 'T-L', 'L-B'):
            flows[c + tag] = p.estimate(p.comparison(c), p.cells(), p.f['post'], p.o['post'], group=v[p.ev] * 2 + (p.cls > 0), n_groups=2 * len(names), nboot=NB2)
            if not tag:
                flows[c + '|routes'] = p.estimate(p.comparison(c), p.cells(), np.stack([p.f['post']] * 3, 1), np.stack([x[k] for k in 'dkn'], 1), group=v[p.ev] * 2 + (p.cls > 0), n_groups=6, nboot=NB2, counts=False)
    keep(DRAWS / f'volume_{name}.npz', flows)
    return {c: volume_tables(fl, f'{name} {c}', VOLUMES.get(c[3:], (None, None))[1]) for c, fl in flows.items()} | {'pairs': pairs}


HABITS = ['receiver under 100 reposts a week', 'receiver with 100 or more']
HABIT = [f'{v}, {h}' for v in VOLUMES[''][1] for h in HABITS]


def habit_tables(fl, label):
    """fl: authors who came only through the relay, by the volume of the pair crossed with the total activity of the receiver."""
    t = fl.table(HABIT) | {k: v for k, v in fl.merged([0, 1] * 3, 2).table(HABITS).items() if k != 'all'}
    for k in (*HABITS, *HABIT):
        if k in t:
            line(f'{label} {k}', t[k])
    return t


def habit_part(p, name):
    """Is it the pair or the receiver? Pairs by their volume crossed with everything the receiver reposts."""
    size = np.bincount(p.ev, weights=p.f['def'] + p.f['pre'] + p.o['def'] + p.o['pre'], minlength=p.n)
    g = np.searchsorted(VOLUMES[''][0], size, side='right') * 2 + (p.e['n_before'] / 26.0 >= 100)
    flows = {c: p.estimate(p.comparison(c), p.cells(), p.f['post'], p.o['post'], group=np.where(p.cls == 0, g[p.ev], -1), n_groups=6, nboot=NB2) for c in ('T-A', 'T-L', 'L-B')}
    keep(DRAWS / f'habit_{name}.npz', flows)
    t = p.comparison('T-A')['t']
    return {c: habit_tables(fl, f'{name} {c}') for c, fl in flows.items()} | {'pairs': {n: int((g[t] == i).sum()) for i, n in enumerate(HABIT)}}


def routes_part(p, name):
    """Flow by the other routes, split in three, against the controls."""
    x, flows = p.detail(d='sum(d) FILTER (WHERE w >= 0)', k='sum(k) FILTER (WHERE w >= 0)', n='sum(n) FILTER (WHERE w >= 0)'), {}
    for c, pair in COMPARISONS.items():
        flows[c] = p.estimate(p.comparison(pair), p.cells(), np.stack([p.f['post']] * 3, 1), np.stack([x[k] for k in 'dkn'], 1), group=np.where(p.cls == 0, 0, 1), n_groups=2, nboot=NB2, counts=False)
    keep(DRAWS / f'routes_{name}.npz', flows)
    return {c: route_tables(fl, f'{name} {c}') for c, fl in flows.items()}


def predict_part(p, name):
    """Pairs grouped by the relay's share of the receiver's reposts of its authors in the definition window. Prediction: share of the flow that goes through
    the relay after the date in control pairs of the group, each group on its own. Observed: loss by the matched estimator."""
    size = lambda x: np.bincount(p.ev, weights=x, minlength=p.n)
    f, o, res = p.f, p.o, {}
    share = size(f['def']) / np.maximum(size(f['def']) + size(o['def']), 1)
    cuts, names = [0, 0.02, 0.05, 0.10, 0.20, 0.40], ['under 2 %', '2 to 5 %', '5 to 10 %', '10 to 20 %', '20 to 40 %', '40 % or more']
    b = step(share, cuts)
    res['groups'] = names
    for c in 'AL':
        cmp = p.comparison(f'T-{c}')
        matched = p.estimate(cmp, p.cells(), f['post'], o['post'], group=b[p.ev], n_groups=6, nboot=NB2, counts=False)
        # the prediction, with the same draws: flows of the control pairs of each group, in units of the treated flow of the group before the date
        plain = p.estimate(cmp, np.zeros(len(p.ev), np.int64), f['post'], o['post'], group=b[p.ev], n_groups=6, nboot=NB2, counts=False, clip=None)
        F = lambda x: x['F_cf'][..., 0]
        A = lambda x: (x['F_cf'] + x['O_cf'])[..., 0]
        pred, bpred = F(plain.point) / A(plain.point), F(plain.boot) / A(plain.boot)
        ob = lambda x: 1 - ((x['F_ob'] + x['O_ob']) / (x['F_cf'] + x['O_cf']))[..., 0]
        ex = lambda x: (x['F_cf'] / (x['F_cf'] + x['O_cf']))[..., 0]
        obs, bobs, exp, bexp = ob(matched.point), ob(matched.boot), ex(matched.point), ex(matched.boot)
        w = A(matched.point) / A(matched.point).sum()                                               # flow of each group
        slope = lambda y, x: (w * (x - (w * x).sum(-1, keepdims=True)) * (y - (w * y).sum(-1, keepdims=True))).sum(-1) / (w * (x - (w * x).sum(-1, keepdims=True)) ** 2).sum(-1)
        n_pairs = np.bincount(b[cmp['t']], minlength=6)
        blk = {n: {'pairs': int(n_pairs[i]), 'predicted': value(pred[i], bpred[:, i]), 'expected': value(exp[i], bexp[:, i]), 'observed': value(obs[i], bobs[:, i]),
                   'share_of_flow': float(w[i])} for i, n in enumerate(names)}
        tot = matched.table()['all']
        blk['all'] = {'pairs': int(n_pairs.sum()), 'predicted': value((w * pred).sum(), (w * bpred).sum(1)), 'expected': tot['expected'], 'observed': tot['observed'],
                      'slope': value(slope(obs, pred), slope(bobs, bpred)), 'slope_on_expected': value(slope(obs, exp), slope(bobs, bexp))}
        for n in names + ['all']:
            line(f"{name} T-{c} {n} ({blk[n]['pairs']:,})", blk[n], ('predicted', 'expected', 'observed'))
        say(f"{name} T-{c} slope on the prediction {blk['all']['slope']}, on the matched expectation {blk['all']['slope_on_expected']}")
        res[c] = blk
    return res


def flow_by_window(p, table):
    """Reposts of each pair by window: vf.parquet, everything that comes through the relay, any author; tot.parquet, everything the receiver reposts."""
    r = {k: np.asarray(v) for k, v in p.con.execute(f"SELECT eid, w, n FROM read_parquet('{p.work / table}') WHERE w >= {W0} AND w < 12").fetchnumpy().items()}
    i = np.minimum(np.searchsorted(p.e['eid'], r['eid']), p.n - 1)
    ok = p.e['eid'][i] == r['eid']
    return {k: np.bincount(i[ok & (r['w'] >= a) & (r['w'] < b)], weights=r['n'][ok & (r['w'] >= a) & (r['w'] < b)].astype(float), minlength=p.n)
            for k, (a, b) in {'def': (W0, -4), 'pre': (-4, 0), 'post': (0, 12)}.items()}


def size_part(p, name):
    """Reposts a week that a pair loses: expected and observed means, the distribution of what the relay carried, and how much of what comes through a relay
    are authors that it had already brought, the ones this study follows."""
    res, cell = {}, p.cells()
    for c in 'AL':
        cmp = p.comparison(f'T-{c}')
        fl = p.estimate(cmp, cell, p.f['post'], p.o['post'], nboot=NB2, counts=False)
        n = cmp['counts']['pairs']
        v = lambda x: {'expected': x['F_cf'].sum((-1, -2)) / n / 12, 'observed': (x['F_cf'] + x['O_cf'] - x['F_ob'] - x['O_ob']).sum((-1, -2)) / n / 12}
        a, b = v(fl.point), v(fl.boot)
        res[c] = {k: value(a[k], b[k]) for k in a}
        say(f'{name} T-{c}, reposts a week per pair:', res[c])
    f_pre = np.bincount(p.ev, weights=p.f['pre'], minlength=p.n) / 4
    a_pre = np.bincount(p.ev, weights=p.f['pre'] + p.o['pre'], minlength=p.n) / 4
    t, a = p.active & (p.kind == 'T'), p.active & (p.kind == 'A')
    f_post = np.bincount(p.ev, weights=p.f['post'], minlength=p.n) / 12
    cuts = [10, 25, 50, 75, 90, 99]
    res |= {'percentiles': cuts, 'relay_flow_a_week_before': np.percentile(f_pre[t], cuts).tolist(), 'mean_relay_flow_a_week_before': float(f_pre[t].mean()),
            'pairs_with_nothing_through_the_relay_before': float((f_pre[t] == 0).mean()),
            'relay_flow_a_week_after_in_controls': np.percentile(f_post[a], cuts).tolist(), 'share_of_the_flow_before': float(f_pre[t].sum() / a_pre[t].sum()),
            'flow_of_the_top_1_percent_of_pairs': float(np.sort(a_pre[t])[-max(1, round(0.01 * t.sum())):].sum() / a_pre[t].sum())}
    every, cmp = flow_by_window(p, 'vf.parquet'), p.comparison('T-A')
    c, w = cmp['c'], cmp['w'][cmp['c']]
    after = {'any_author': (every['post'][c] * w).sum() / w.sum() / 12, 'authors_of_the_panel': (f_post[c] * w).sum() / w.sum()}
    res['through_the_relay_a_week_after_in_controls'] = {k: float(v) for k, v in after.items()} | {'share_of_the_panel': float(after['authors_of_the_panel'] / after['any_author'])}
    say(name, res)
    return res


def supply_part(p, name):
    """g: how the author's root posts per week moved from the four weeks before to the twelve after (one post added on each side, at most CAP). The estimator
    then puts treated and controls in units of their flow before times g, so that an author who posts less is expected to be reposted less."""
    r = p.con.execute(f"""SELECT x.sid, coalesce(y.known, FALSE) AS known, coalesce(y.r_pre, 0) AS r0, coalesce(y.r_post, 0) AS r1 FROM read_parquet('{p.work / 'ea.parquet'}') x
                          LEFT JOIN read_parquet('{p.work / 'eposts.parquet'}') y ON y.eid = x.eid AND y.author_h = x.author_h WHERE {p.which.replace('eid', 'x.eid', 1)} ORDER BY 1""").fetchnumpy()
    assert np.array_equal(np.asarray(r['sid']), p.sid)
    known, r0, r1 = np.asarray(r['known']).astype(bool), np.asarray(r['r0'], float), np.asarray(r['r1'], float)
    f, o, cell, res, flows = p.f, p.o, p.cells(), {}, {}
    fb, ob = f['def'] + f['pre'], o['def'] + o['pre']
    a = f['pre'] + o['pre']
    res['known'] = {k: float(a[known & (p.kind[p.ev] == k)].sum() / a[p.kind[p.ev] == k].sum()) for k in 'TAL'}
    group = np.where(known, np.where(p.cls == 0, 0, 1), -1)
    for cap in (3.0, 1.5, 10.0):
        g = np.minimum(cap, (r1 + 1) / (3 * r0 + 1))
        for c in 'AL':
            cmp = p.comparison(f'T-{c}')
            for lab, base in (('held constant', dict(f_base=fb * g, o_base=ob * g)),) + ((('not held', dict(f_base=fb, o_base=ob)),) if cap == 3 else ()):
                fl = flows[f'{lab}, cap {cap:g}|{c}'] = p.estimate(cmp, cell, f['post'], o['post'], group=group, n_groups=2, nboot=NB2, **base)
                res[f'{lab}, cap {cap:g}|{c}'] = check_tables(fl, f'{name} T-{c} supply {lab}, cap {cap:g}')
            # the supply itself: flow before times g, treated over controls with the same history
            s = p.estimate(cmp, cell, ob * g, ob * g, group=group, n_groups=2, nboot=NB2, counts=False)
            res[f'supply of the authors, cap {cap:g}|{c}'] = s.table(keys=('other_routes',))['all']['other_routes']
            line(f'{name} T-{c} flow by other routes before, times g, over controls, cap {cap:g}', {'other_routes': res[f'supply of the authors, cap {cap:g}|{c}']})
    keep(DRAWS / f'supply_{name}.npz', flows)
    return res


def follows_part(p, name):
    """Authors that the receiver already followed at the date, and those it starts to follow in the twelve weeks after, against the controls of the same cell."""
    rel = follow_week(p)
    already, starts, zero = rel < 0, ((rel >= 0) & (rel < 12)).astype(float), np.zeros(len(p.ev))
    t = (p.active & (p.kind == 'T'))[p.ev]
    res = {'already_followed': {k: float(already[t & m].mean()) for k, m in ((ONLY, p.cls == 0), ('other authors', p.cls > 0))}}
    group = np.where(already, -1, np.where(p.cls == 0, 0, 1))
    flows = {}
    for c in 'AL':
        fl = flows[c] = p.estimate(p.comparison(f'T-{c}'), p.cells(), zero, starts, group=group, n_groups=2, nboot=NB2, counts=False, clip=1.0)       # a share, not a flow: no scale
        res[c] = follow_tables(fl, f'{name} T-{c}')
    keep(DRAWS / f'follows_{name}.npz', flows)
    say(name, res['already_followed'])
    return res


def open_part(p, name):
    """Were the open routes used? Authors with another route open before the date against the rest, each against the controls of the same history.
    followed: the receiver already followed the author at the date (all the authors of the panel; its own feed is an open route for everything the author posts).
    sampled: one of the reposts looked up by removal_redundancy.py had another route open, against authors with none (up to four reposts of each pair and of one
    control). If open routes had been used, what the relay would have brought of these authors would have come back."""
    f, o, cell, res, flows = p.f, p.o, p.cells(), {}, {}
    already = follow_week(p) < 0
    # the sampled authors: open if any of their sampled reposts was
    r = p.con.execute(f"""SELECT x.sid, max((z.direct OR z.n_other > 0)::INT) AS open, avg((z.direct OR z.n_other > 0)::INT) AS mean, count(*) AS n
                          FROM read_parquet('{MAIN / 'redundancy/looked_up.parquet'}') z
                          JOIN read_parquet('{p.work / 'events.parquet'}') e ON e.kind = z.kind AND e.v_h = z.v_h AND e.p_h = z.p_h AND e.t_ev = z.t_ev
                          JOIN read_parquet('{p.work / 'ea.parquet'}') x ON x.eid = e.eid AND x.author_h = z.author_h WHERE e.n_pre >= 1 AND e.n_keep > 0 GROUP BY 1""").fetchnumpy()
    i = np.searchsorted(p.sid, np.asarray(r['sid']))
    state = np.full(len(p.ev), -1)
    state[i] = np.asarray(r['open'])
    seen = np.zeros(p.n, bool)
    seen[p.ev[i]] = True                                                                   # pairs with sampled authors: the treated ones and one control of each
    # how lasting an open route is: with two sampled reposts of an author, how often the second had one when the first did
    n, m = np.asarray(r['n']), np.asarray(r['mean'])
    res['lasting'] = {}
    for k, sel in ((ONLY, p.cls[i] == 0), ('all', np.ones(len(i), bool))):
        a, b = n[sel & (n > 1)], (n * m)[sel & (n > 1)]
        res['lasting'][k] = float((b * (b - 1)).sum() / (b * (a - 1)).sum())
    say(f"{name}: an open route is there again in another sampled repost of the same author: {res['lasting']}")
    # and how many of the sampled reposts had one, by the volume of the pair, for the treated pairs and the authors who came only through the relay
    size = np.bincount(p.ev, weights=f['def'] + f['pre'] + o['def'] + o['pre'], minlength=p.n)
    v, sel = np.searchsorted(VOLUMES[''][0], size, side='right')[p.ev[i]], (p.cls[i] == 0) & (p.kind[p.ev[i]] == 'T')
    res['sampled_reposts_by_volume'] = {k: {'open': float((n * m)[sel & (v == g)].sum()), 'reposts': float(n[sel & (v == g)].sum())} for g, k in enumerate(VOLUMES[''][1])}
    say(f"{name}: sampled reposts with another route open, by volume of the pair: {res['sampled_reposts_by_volume']}")
    for kind, state, pairs, comparisons in (('followed', already.astype(int), None, ('T-A', 'T-L', 'L-B')), ('sampled', state, seen, ('T-A',))):
        g = np.where(state < 0, -1, state * 2 + (p.cls > 0))
        for cmp in comparisons:
            flows[f'{kind}|{cmp}'] = p.estimate(p.comparison(cmp, pairs), cell, f['post'], o['post'], group=g, n_groups=4, nboot=NB2)
            res[f'{kind}|{cmp}'] = open_tables(flows[f'{kind}|{cmp}'], f'{name} {cmp} {kind}')
    keep(DRAWS / f'open_{name}.npz', flows)
    return res


def activity_part(p, name):
    """The same estimator with the pair as the unit. Through the relay, any author; by other routes, everything else the receiver reposts. Then without what the
    receiver reposts of the relay's authors, which leaves what has nothing to do with the relay."""
    tot, via = flow_by_window(p, 'tot.parquet'), flow_by_window(p, 'vf.parquet')
    own = {k: np.bincount(p.ev, weights=p.o[k], minlength=p.n) for k in p.o}                      # the relay's authors, by other routes
    u = copy.copy(p)
    u.ev, u.cls, u.share = np.arange(p.n), np.zeros(p.n, int), np.zeros(p.n, int)
    u.f = via
    u.o = {k: np.maximum(tot[k] - via[k], 0) for k in tot}
    steps = dict(f_def=[10, 20, 50], o_def=[0, 100, 300, 1000, 3000, 10000, 30000], f_pre=[1, 3, 10], o_pre=[0, 20, 60, 200, 600, 2000, 6000])
    cmp, cell, res = p.comparison('T-L'), u.cells(steps), {}
    t = u.estimate(cmp, cell, u.f['post'], u.o['post'], nboot=NB2, counts=False).table()['all']
    rest = {k: np.maximum(u.o[k] - own[k], 0) for k in own}
    v = u.estimate(cmp, cell, np.zeros(p.n), rest['post'], o_base=rest['def'] + rest['pre'], nboot=NB2, counts=False).table()['all']
    res = {'everything': t, 'unrelated': v['other_routes']}
    line(f'{name} T-L everything the receiver reposts', t, ('expected', 'observed', 'other_routes'))
    line(f'{name} T-L what has nothing to do with the relay', v, ('other_routes',))
    return res


PARTS = dict(open=(open_part, 'TALB'), follows=(follows_part, 'TAL'), activity=(activity_part, 'TL'), supply=(supply_part, 'TAL'), main=(main_part, 'TALB'), weeks=(weeks_part, 'TAL'), checks=(checks_part, 'TALB'), periods=(periods_part, 'TALB'), habit=(habit_part, 'TALB'), net=(net_part, 'TALB'), groups=(groups_part, 'TALB'), volume=(volume_part, 'TALB'), routes=(routes_part, 'TALB'), predict=(predict_part, 'TAL'), size=(size_part, 'TAL'))


# ---------------------------------------------------------------- both experiments

def together(works):
    """All the pairs of the two experiments as one set."""
    names = [n for n, _ in works]

    def pool(part):
        files = [DRAWS / f'{part}_{n}.npz' for n in names]
        if not all(f.exists() for f in files):
            say(f'{part}: not estimated in every experiment, left out')
            return {}
        x = [kept(f) for f in files]
        return {k: pooled([y[k] for y in x]) for k in x[0] if all(k in y for y in x)}
    res = {c: main_tables(fl, f'both {COMPARISONS[c]}') for c, fl in pool('main').items()}
    res |= {f'adult authors|{c}': adult_tables(fl, f'both {COMPARISONS[c]}') for c, fl in pool('adult').items()}
    res |= {f'follows|{c}': follow_tables(fl, f'both T-{c}') for c, fl in pool('follows').items()}
    res |= {f'routes|{c}': route_tables(fl, f'both {c}') for c, fl in pool('routes').items()}
    res |= {f'volume|{k}': volume_tables(fl, f'both {k}', VOLUMES.get(k[3:], (None, None))[1]) for k, fl in pool('volume').items()}
    res |= {f'open|{k}': open_tables(fl, f'both {k}') for k, fl in pool('open').items()}
    res |= {f'supply|{k}': check_tables(fl, f'both supply {k}') for k, fl in pool('supply').items()}
    for k, fl in pool('net').items():
        res[k] = route_tables(fl.merged([0, 0, 1], 2), f'both {k}') if k.endswith('by route') else net_tables(fl, f'both {k}')
    res['checks'] = {k: change_tables(fl, 'both') if k == CHANGE else check_tables(fl, f'both {k}') for k, fl in pool('checks').items()}
    res['periods'] = {k: check_tables(fl, f'both {k}') for k, fl in pool('periods').items()}
    res |= {f'habit|{k}': habit_tables(fl, f'both {k}') for k, fl in pool('habit').items()}
    # receivers that take part in both: the same draws of receivers in the two experiments
    ps = [Pairs(w, 'TAL') for _, w in works]
    t = [np.unique(p.receiver[p.active & (p.kind == 'T')]) for p in ps]
    shared = np.intersect1d(*t)
    res['receivers'] = {names[0]: len(t[0]), names[1]: len(t[1]), 'in_both': len(shared), 'pairs_of_shared_receivers': {n: int((np.isin(p.receiver, shared) & p.active & (p.kind == 'T')).sum()) for n, p in zip(names, ps)}}
    res['relays_in_both'] = int(len(np.intersect1d(*(np.unique(p.relay[p.active & np.isin(p.kind, ['T', 'L'])]) for p in ps))))
    say('receivers of the treated pairs:', res['receivers'], 'relays of T or L in both:', res['relays_in_both'])
    universe = np.unique(np.concatenate([p.receiver[p.active] for p in ps]))
    for c in 'AL':
        fl = [p.estimate(p.comparison(f'T-{c}'), p.cells(), p.f['post'], p.o['post'], group=np.where(p.cls == 0, 0, 1), n_groups=2, nboot=NB2, by='receiver', universe=universe) for p in ps]
        t = pooled(fl, paired=True).table([ONLY, 'other authors'])
        r = [x.ratios(x.boot, True)['observed'][:, 0, 0] for x in fl]
        res[f'receivers drawn once|{c}'] = t | {'correlation_of_the_observed_loss': float(np.corrcoef(*r)[0, 1])}
        for k in ('all', ONLY):
            line(f'both T-{c}, receivers drawn once, {k}', t[k])
        say('correlation between the two experiments', res[f'receivers drawn once|{c}']['correlation_of_the_observed_loss'])
    return res


def main():
    np.seterr(divide='ignore', invalid='ignore')
    OUT.mkdir(parents=True, exist_ok=True)
    name, where, parts = sys.argv[1:4]
    if name == 'both':
        (OUT / 'together.json').write_text(json.dumps(together([x.split('=', 1) for x in where.split(',')]), indent=1))
        return
    parts = parts.split(',')
    p = Pairs(where, ''.join(sorted(set(''.join(PARTS[x][1] for x in parts)))))
    say(f'{name}: {len(p.ev):,} authors in pairs, pairs by kind {dict(zip(*np.unique(p.kind[p.active], return_counts=True)))}')
    for x in parts:
        (OUT / f'{name}_{x}.json').write_text(json.dumps(PARTS[x][0](p, name), indent=1))
        say(f'{name}: {x} done')


if __name__ == '__main__':
    main()
