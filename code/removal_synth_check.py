"""Estimates on simulated data against the known answer, computed on the very authors that the panel selected: the quantities of the main table, the full
placebo, the main quantities with pairs matched also by the quarter of the date, the pairs divided by volume and each pair with the same weight. In the
simulation the rerouted share is the same for every pair, so the last two have to give the same answer as the rest.

  python removal_synth_check.py <directory of removal_synth.py> <directory of the panel> [output.json]

Exit status 1 if the interval of any main quantity misses the answer by more than 0.10, which is far beyond what the sample size explains.
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from removal_main import VOLUMES  # noqa: E402
from removal_matched import CLASSES, Pairs  # noqa: E402


def main():
    np.seterr(divide='ignore', invalid='ignore')
    src, panel = Path(sys.argv[1]), Path(sys.argv[2])
    truth = json.loads((src / 'truth.json').read_text())
    p = Pairs(panel, 'TALB')
    r = p.con.execute(f"""SELECT a.sid, coalesce(t.would_have, 0) AS f, coalesce(t.moved, 0) AS m FROM read_parquet('{panel / 'ea.parquet'}') a
                          JOIN read_parquet('{panel / 'events.parquet'}') e USING (eid)
                          LEFT JOIN read_parquet('{src / 'truth.parquet'}') t ON t.v_h = e.v_h AND t.p_h = e.p_h AND t.author_h = a.author_h
                          WHERE {p.which.replace('eid', 'a.eid', 1)} ORDER BY a.sid""").fetchnumpy()
    f, m = np.asarray(r['f'], float), np.asarray(r['m'], float)
    cell, res, bad = p.cells(), {'truth': truth, 'pairs': {}}, 0
    quarter = np.array([(int(m[:4]) - 2025) * 4 + (int(m[5:7]) - 1) // 3 for m in p.month])
    for name, k in (('T-A', cell), ('T-L', cell), ('L-B', cell), ('T-A by quarter', cell * 20 + quarter[p.ev]), ('T-L by quarter', cell * 20 + quarter[p.ev])):
        cmp = p.comparison(name[:3])
        fl = p.estimate(cmp, k, p.f['post'], p.o['post'], group=p.cls, n_groups=4, nboot=int(os.environ.get('REMOVAL_BOOT', 1000))).table(CLASSES)
        t = cmp['t'][p.ev]
        res['pairs'][name] = cmp['counts']
        for g, sel in (('all', t), (CLASSES[0], t & (p.cls == 0))):
            rest = p.o['post'][sel] - (m[sel] if name != 'L-B' else 0)                                          # by other routes, had the relay stayed
            if name == 'L-B':
                want = {'observed': 0.0, 'other_routes': 1.0, 'relay_left': 1.0} if g == 'all' else {'rerouted': 0.0, 'authors_rerouted': 0.0, 'relay_left': 1.0}
            else:
                alone = (f[sel] > 0) & (rest == 0)
                want = {'expected': f[sel].sum() / (f[sel].sum() + rest.sum()), 'observed': (f[sel].sum() - m[sel].sum()) / (f[sel].sum() + rest.sum()),
                        'rerouted': m[sel].sum() / max(f[sel].sum(), 1), 'authors_rerouted': (alone & (m[sel] > 0)).sum() / max(alone.sum(), 1)}
            for q, w in want.items():
                v = fl[g][q]
                inside = v['ci'][0] <= w <= v['ci'][1]
                off = max(v['ci'][0] - w, w - v['ci'][1], 0)
                bad += off > 0.10
                res.setdefault(f'{name}|{g}', {})[q] = {'truth': float(w), 'estimate': v['value'], 'ci': v['ci'], 'inside': bool(inside)}
                print(f"   {name}  {g:24s} {q:17s} truth {w:6.3f}   estimate {v['value']:6.3f} [{v['ci'][0]:6.3f}, {v['ci'][1]:6.3f}]  {'ok' if inside else 'outside the interval by %.3f' % off}")
    f0, o0 = p.f['def'] + p.f['pre'], p.o['def'] + p.o['pre']
    size, after = (np.bincount(p.ev, weights=x, minlength=p.n) for x in (f0 + o0, p.f['post'] + p.o['post']))
    volume = np.searchsorted(VOLUMES[''][0], size, side='right')[p.ev]
    cut = np.minimum(1, 3 * size * 12 / 26 / np.maximum(after, 1))[p.ev]
    cmp, names = p.comparison('T-A'), VOLUMES[''][1]
    t = cmp['t'][p.ev] & (p.cls == 0)
    kw = dict(group=np.where(p.cls == 0, volume, -1), n_groups=3, nboot=int(os.environ.get('REMOVAL_BOOT', 1000)))
    groups = p.estimate(cmp, cell, p.f['post'], p.o['post'], **kw).table(names)
    even = p.estimate(cmp, cell, p.f['post'] * cut, p.o['post'] * cut, pair_equal=True, **kw).table(names)['all']
    each = (1 / np.maximum(size, 1))[p.ev]
    for k, v, w in [(n, groups[n]['rerouted'], m[t & (volume == g)].sum() / f[t & (volume == g)].sum()) for g, n in enumerate(names)] + [
            ('each pair the same', even['rerouted'], (m * each)[t].sum() / (f * each)[t].sum())]:
        inside, off = v['ci'][0] <= w <= v['ci'][1], max(v['ci'][0] - w, w - v['ci'][1], 0)
        bad += off > 0.10
        res.setdefault('T-A|only through the relay, by pairs', {})[k] = {'truth': float(w), 'estimate': v['value'], 'ci': v['ci'], 'inside': bool(inside)}
        print(f"   T-A  only through the relay, {k:18s} rerouted  truth {w:6.3f}   estimate {v['value']:6.3f} [{v['ci'][0]:6.3f}, {v['ci'][1]:6.3f}]  {'ok' if inside else 'outside the interval by %.3f' % off}")
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(json.dumps(res, indent=1))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
