"""How the estimator behaves when the answer is known: mean estimate and coverage of the intervals over repeated draws.

Flows are simulated author by author, without the event panel (removal_synth.py covers that part), so that many draws are cheap. Scenarios:
  even        every author with the same rates, exclusive authors without any flow by other routes
  uneven      heavy tails between pairs, relays and authors, background flow by other routes, and a change after the date specific to each pair
  surge       the same, and the treated pairs run 25 % above their own level in the four weeks before the date, only then. No design that takes
              those weeks as the reference can tell a passing surge from a lasting one; this shows the size and the sign of the error.
Truth: rerouted share of 0, 0.25 and 0.50.

  python removal_mc.py [scenario ...]        Output: results/monte_carlo_<scenario>.json       REMOVAL_DRAWS  draws of each case (120)
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from removal_matched import Pairs  # noqa: E402

OUT = Path(os.environ.get('REMOVAL_AGG', Path(__file__).resolve().parent.parent / 'results'))
DRAWS = int(os.environ.get('REMOVAL_DRAWS', 120))
SCENARIOS = {'even': dict(relays=600, pairs=4, authors=7, heavy=False, background=0.0, surge=0.0),
             'uneven': dict(relays=400, pairs=5, authors=15, heavy=True, background=0.02, surge=0.0),
             'surge': dict(relays=400, pairs=5, authors=15, heavy=True, background=0.02, surge=0.25)}


class Drawn(Pairs):
    """Pairs with simulated flows: `pairs` treated pairs per relay, each with three control pairs of the same receiver."""

    def __init__(self, rng, share, relays, pairs, authors, heavy, background, surge):
        nt = relays * pairs
        of_relay = np.repeat(np.arange(relays), pairs)
        self.kind = np.concatenate([np.full(nt, 'T'), np.full(3 * nt, 'A')])
        self.parent = np.concatenate([np.arange(nt), np.repeat(np.arange(nt), 3)])
        self.n = 4 * nt
        ev = np.repeat(np.arange(self.n), authors)
        m = len(ev)
        one = np.ones(m)
        level = np.exp(rng.normal(-.18, .6, nt))[self.parent][ev] * np.exp(rng.normal(-.08, .4, relays))[of_relay[self.parent]][ev] if heavy else one
        by_relay = (np.exp(rng.normal(-2.2, 1.1, m)) if heavy else one) * level
        others = np.where(rng.random(m) < .4, np.exp(rng.normal(-1.5, 1.4, m)), background) * level if heavy else np.where(rng.random(m) < .3, .5, background)
        own = np.exp(rng.normal(0, .25, self.n))[ev] if heavy else one
        t = self.kind[ev] == 'T'
        up = np.where(t, 1 + surge, 1.0)
        y = {'f_def': rng.poisson(by_relay * 22), 'o_def': rng.poisson(others * 22), 'f_pre': rng.poisson(by_relay * 4 * up), 'o_pre': rng.poisson(others * 4 * up)}
        f1, o1 = rng.poisson(by_relay * 12 * .75 * own), rng.poisson(others * 12 * .9 * own)
        moved = rng.binomial(f1, share)
        y['f_post'], y['o_post'] = np.where(t, 0, f1), np.where(t, o1 + moved, o1)
        keep = y['f_def'] >= 1
        self.relay, self.receiver, self.month = of_relay[self.parent], self.parent, np.full(self.n, '2026-01')
        self.e = {'p_h': np.where(self.kind == 'T', self.relay, 10 ** 6 + np.arange(self.n))}
        self.active = np.bincount(ev[keep], weights=y['f_pre'][keep], minlength=self.n) >= 1
        self.ev = ev[keep]
        self.f, self.o = ({w: y[f'{r}_{w}'][keep].astype(float) for w in ('def', 'pre', 'post')} for r in 'fo')
        only = (y['o_def'] == 0)[keep]
        self.cls = np.where(only, 0, 1)
        s = self.f['def'] / (self.f['def'] + self.o['def'])
        self.share = np.where(only, np.where(self.f['def'] == 1, 0, 1), np.where(s >= .5, 2, np.where(s >= .25, 3, np.where(s >= .1, 4, 5))))
        on = (self.active[ev] & t)[keep]
        self.truth = {k: float(moved[keep][on & g].sum() / max(f1[keep][on & g].sum(), 1)) for k, g in (('all', np.ones(len(only), bool)), ('only through the relay', only))}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for sc in sys.argv[1:] or SCENARIOS:
        res = {}
        for share in (0.0, 0.25, 0.5):
            est, tru, cov = ({k: [] for k in ('all', 'only through the relay')} for _ in range(3))
            for r in range(DRAWS):
                p = Drawn(np.random.default_rng([r, int(100 * share), 7]), share, **SCENARIOS[sc])
                t = p.estimate(p.comparison('T-A'), p.cells(), p.f['post'], p.o['post'], group=p.cls, n_groups=2, nboot=200, seed=r, counts=False).table(['only through the relay', 'other'], keys=('rerouted',))
                for k in est:
                    v = t[k]['rerouted']
                    est[k].append(v['value'])
                    tru[k].append(p.truth[k])
                    cov[k].append(v['ci'][0] <= p.truth[k] <= v['ci'][1])
            res[f'{share:g}'] = {k: {'truth': float(np.mean(tru[k])), 'mean': float(np.mean(est[k])), 'sd': float(np.std(est[k])), 'covered': float(np.mean(cov[k]))} for k in est}
            print(sc, share, ' '.join(f"{k}: truth {v['truth']:.3f} mean {v['mean']:+.3f} sd {v['sd']:.3f} covered {v['covered']:.2f} |" for k, v in res[f'{share:g}'].items()), flush=True)
        (OUT / f'monte_carlo_{sc}.json').write_text(json.dumps({'draws': DRAWS, 'cases': res}, indent=1))


if __name__ == '__main__':
    main()
