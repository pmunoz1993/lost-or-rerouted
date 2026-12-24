"""The estimator of the study. Every estimate on the receivers' side comes from here: totals, weekly curves, groups, placebos.

Unit: an author within a pair (receiver, relay, date T). F is what the receiver reposts of the author through the relay and O
what it reposts by any other route. Windows, in weeks from T: definition [-26, -4), baseline [-4, 0), outcome [0, 12).

What would have happened. Authors are put in cells k by their history with the receiver: reposts through the relay and by other
routes in the definition window and in the baseline (in steps, see STEPS), where else they came from (CLASSES) and the relay's
share of them (SHARES). With n_k authors in treated pairs, and bars for means over the authors of the cell,

    F^ = sum_k n_k * mean_c(F_after) * g(mean_t(F_before) / mean_c(F_before)),   the same for O^,

where t and c are treated and control pairs, «before» is the 26 weeks up to T, and g keeps the ratio between 1/CLIP and CLIP. The
ratio only matters in the open-ended cells, where authors of the same cell can have different volumes. Then

    expected loss  L0 = F^ / (F^ + O^)          loss if nothing arrives by another route
    observed loss  L  = 1 - (F + O) / (F^ + O^)
    other routes      = O / O^
    rerouted       r  = (O - O^) / F^            so that L = L0 (1 - r) once the relay is gone (F = 0)
    rerouted, each author counting once = (authors reposted by another route after T, minus those expected from the controls) /
                                          (authors expected to come through the relay and by no other route)

Comparisons:  T-A  treated against other relays of the same receiver;      T-L  against pairs whose relay disappears later;
              L-B  placebo: later pairs at their placebo date, as if treated, against other relays of the same receiver;
              A-B  spillover: the other relays of receivers that lost one against those of receivers that did not.
Intervals: percentile bootstrap over relays, the unit that disappears, each with all its pairs (a control linked to a treated pair goes
with the relay of that pair).
"""
import json
import os
from pathlib import Path

import duckdb
import numpy as np
from scipy import sparse
from scipy.stats import chi2

MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
W0, W1 = -26, 12
STEPS = dict(f_def=[1, 2, 3, 5, 9], o_def=[0, 1, 2, 3, 5, 9, 17, 33, 65], f_pre=[0, 1, 2, 3], o_pre=[0, 1, 2, 3, 5, 9, 17])
FINE = dict(f_def=[1, 2, 3, 4, 5, 7, 9, 13, 19, 33, 65], o_def=[0, 1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 65, 129, 257],
            f_pre=[0, 1, 2, 3, 4, 6, 9, 17], o_pre=[0, 1, 2, 3, 4, 5, 7, 9, 13, 17, 33, 65])
CLIP = 3.0
CLASSES = ['only through the relay', 'also direct', 'also through another account', 'both']
SHARES = ['only through the relay, once', 'only through the relay, 2+ times', '50 % or more', '25 to 50 %', '10 to 25 %', 'under 10 %']
SEED = 20261224


def q(x, axis=0):
    """Percentile interval at 95 %; a replicate without data is dropped."""
    lo, hi = np.nanpercentile(x, [2.5, 97.5], axis=axis)
    return [float(lo), float(hi)] if np.ndim(lo) == 0 else [np.asarray(lo).tolist(), np.asarray(hi).tolist()]


def step(x, cuts):
    return np.clip(np.searchsorted(np.asarray(cuts), x, side='right') - 1, 0, len(cuts) - 1)


class Pairs:
    """Pairs of one experiment and the flow of each of their authors, by route and window (and by week when it is asked for)."""

    def __init__(self, work, kinds='TAL', memory='3GB', threads=2):
        """kinds: whose authors are loaded (the list of pairs is always complete)."""
        self.work = Path(work)
        self.con = duckdb.connect(config={'threads': threads, 'memory_limit': memory})
        e = self.con.execute(f"""SELECT eid, kind, coalesce(teid, eid) AS teid, v_h, p_h, t_ev, month, n_def, n_pre, n_keep, n_other_van, n_via_before, n_before, gone_later
                                 FROM read_parquet('{self.work / 'events.parquet'}') ORDER BY eid""").fetchnumpy()
        self.e = {k: np.asarray(v) for k, v in e.items()}
        self.n = len(self.e['eid'])
        self.kind = self.e['kind'].astype(str)
        linked = np.isin(self.kind, ['A', 'B'])
        self.parent = np.where(linked, np.searchsorted(self.e['eid'], self.e['teid']), np.arange(self.n))     # row of the pair a control belongs to
        self.relay = self.e['p_h'][self.parent]                                                              # cluster of the bootstrap
        self.receiver = self.e['v_h']
        self.month = self.e['month'].astype(str)
        self.gone_later = np.asarray(self.e['gone_later']).astype(bool)                                      # of a control: gone by the time of the crawl
        self.acct = os.environ.get('REMOVAL_ACCT', str((self.work if (self.work / 'acct.parquet').exists() else self.work.parent) / 'acct.parquet'))
        self.active = (self.e['n_keep'] > 0) & (self.e['n_pre'] >= 1)                                         # in use in the baseline
        self.which = f"eid IN (SELECT eid FROM read_parquet('{self.work / 'events.parquet'}') WHERE n_pre >= 1 AND kind IN ({', '.join(repr(k) for k in kinds)}))"
        a = self.con.execute(f"""SELECT sid, eid, author_h, f_def, d_def, o_def, f_pre, d_pre, o_pre, f_post, d_post, o_post
                                 FROM read_parquet('{self.work / 'ea.parquet'}') WHERE {self.which} ORDER BY sid""").fetchnumpy()
        self.sid = np.asarray(a.pop('sid'))
        self.ev = np.searchsorted(self.e['eid'], np.asarray(a.pop('eid')))
        self.author = np.asarray(a.pop('author_h'))
        d = {k: np.asarray(v).astype(np.float64) for k, v in a.items()}
        self.f = {w: d[f'f_{w}'] for w in ('def', 'pre', 'post')}
        self.o = {w: d[f'd_{w}'] + d[f'o_{w}'] for w in ('def', 'pre', 'post')}
        self.d = {w: d[f'd_{w}'] for w in ('def', 'pre', 'post')}
        self.cls = np.where(self.o['def'] == 0, 0, np.where(d['o_def'] == 0, 1, np.where(d['d_def'] == 0, 2, 3)))
        s = self.f['def'] / np.maximum(self.f['def'] + self.o['def'], 1)
        self.share = np.where(self.o['def'] == 0, np.where(self.f['def'] == 1, 0, 1), np.where(s >= 0.5, 2, np.where(s >= 0.25, 3, np.where(s >= 0.10, 4, 5))))

    def detail(self, **exprs):
        """Sums over the weekly table, one array per expression in SQL over (w, f, d, k, n); 0 where the author has no such week."""
        cols = ', '.join(f'coalesce({v}, 0) AS {k}' for k, v in exprs.items())
        r = self.con.execute(f"""SELECT sid, {cols} FROM read_parquet('{self.work / 'eaw.parquet'}')
                                 WHERE sid IN (SELECT sid FROM read_parquet('{self.work / 'ea.parquet'}') WHERE {self.which}) GROUP BY sid ORDER BY sid""").fetchnumpy()
        assert np.array_equal(np.asarray(r['sid']), self.sid)
        return {k: np.asarray(r[k]).astype(np.float64) for k in exprs}

    # ---- cells
    def cells(self, steps=STEPS, baseline=True, groups=True):
        """Cell of each author. baseline=False: by the definition window alone. groups=True: also by class and by share."""
        k = step(self.f['def'], steps['f_def']) * 100 + step(self.o['def'], steps['o_def'])
        if baseline:
            k = k * 10000 + step(self.f['pre'], steps['f_pre']) * 100 + step(self.o['pre'], steps['o_pre'])
        return k * 100 + self.cls * 10 + self.share if groups else k

    # ---- comparisons
    def comparison(self, name, mask=None):
        """Rows of the treated and of the control pairs, and the weight of each. mask: pairs to keep (a control follows its pair)."""
        t_kind, c_kind = name.split('-')
        ok = self.active if mask is None else self.active & mask
        t, c = ok & (self.kind == t_kind), ok & (self.kind == c_kind)
        w = np.zeros(self.n)
        if name in ('T-A', 'L-B'):                                   # controls linked to each treated pair: together they weigh as much as it
            c &= t[self.parent]
            k = np.bincount(self.parent[c], minlength=self.n)
            t &= k > 0
            w[c] = 1 / k[self.parent[c]]
        else:                                                        # controls of other receivers, weighted to the months of the treated pairs
            months, m = np.unique(self.month, return_inverse=True)
            nt, nc = np.bincount(m[t], minlength=len(months)), np.bincount(m[c], minlength=len(months))
            good = (nt > 0) & (nc > 0)
            t, c = t & good[m], c & good[m]
            w[c] = (nt / np.maximum(nc, 1))[m[c]]
        w[t] = 1.0
        if t.sum() == 0 or c.sum() == 0:
            return None
        return dict(name=name, t=t, c=c, w=w, linked=name in ('T-A', 'L-B'),
                    counts=dict(pairs=int(t.sum()), controls=int(c.sum()), relays=int(len(np.unique(self.relay[t]))), receivers=int(len(np.unique(self.receiver[t]))),
                                control_relays=int(len(np.unique(self.e['p_h'][c])))))

    def draws(self, cmp, nboot, seed, by='relay', universe=None, size=100):
        """Clusters of the treated and of the control pairs, and a generator of their bootstrap counts. The clusters are drawn from all those that
        take part, so one that appears on both sides (a relay before and at its disappearance) is drawn once. universe: clusters of more than one
        experiment, to draw the same ones in each of them."""
        lab = self.relay if by == 'relay' else self.receiver
        ut, uc = np.unique(lab[cmp['t']]), np.unique(lab[cmp['c']])
        u = np.union1d(ut, uc) if universe is None else universe
        pt, pc = np.searchsorted(u, ut), np.searchsorted(u, uc)

        def batches():
            rng = np.random.default_rng(seed)
            for i in range(0, nboot, size):
                k = rng.multinomial(len(u), np.full(len(u), 1 / len(u)), size=min(size, nboot - i)).astype(np.float64)
                yield k[:, pt], k[:, pc]
        return np.searchsorted(ut, lab[cmp['t']]), np.searchsorted(uc, lab[cmp['c']]), len(ut), len(uc), batches

    # ---- estimation
    def estimate(self, cmp, cell, f_out, o_out, group=None, n_groups=1, f_base=None, o_base=None, counts=True, pair_equal=False, nboot=1000, seed=SEED,
                 by='relay', universe=None, clip=CLIP, author_weight=None):
        """f_out, o_out: flow by the relay and by other routes to explain, (authors,) or (authors, periods). group: group of each author (a function of
        the cell once it is crossed with it). Returns {name: (value, replicates)} with arrays (groups, periods) and (nboot, groups, periods)."""
        f_out, o_out = (x[:, None] if x.ndim == 1 else x for x in (f_out, o_out))
        f_base = self.f['def'] + self.f['pre'] if f_base is None else f_base
        o_base = self.o['def'] + self.o['pre'] if o_base is None else o_base
        p = f_out.shape[1]
        group = np.zeros(len(self.ev), np.int64) if group is None else np.asarray(group, np.int64)
        in_t, in_c = cmp['t'][self.ev], cmp['c'][self.ev]
        use = (in_t | in_c) & (group >= 0)
        keys = np.asarray(cell[use], np.int64) * max(n_groups, 1) + group[use]
        u, inv = np.unique(keys, return_inverse=True)
        k_of = np.zeros(len(self.ev), np.int64)
        k_of[use] = inv
        g_of = u % max(n_groups, 1)
        it, ic, n_ut, n_uc, batches = self.draws(cmp, nboot, seed, by, universe)
        row = np.zeros(self.n, np.int64)
        row[cmp['t']], row[cmp['c']] = it, ic
        w_ev = cmp['w'].copy()
        if pair_equal:                                               # each pair in units of its own flow in the 26 weeks before
            size = np.bincount(self.ev, weights=f_base + o_base, minlength=self.n)
            w_ev = w_ev / np.maximum(size, 1)
        tot = f_out.sum(1), o_out.sum(1)
        cols = [np.ones(len(self.ev)), f_base, o_base] + [f_out[:, i] for i in range(p)] + [o_out[:, i] for i in range(p)]
        if counts:
            cols += [(tot[1] > 0).astype(np.float64), ((tot[0] > 0) & (tot[1] == 0)).astype(np.float64)]
        nc = len(cols)

        def table(sel, ncl):
            idx = np.flatnonzero(sel & (group >= 0))
            w = w_ev[self.ev[idx]] * (1.0 if author_weight is None else author_weight[idx])
            r, c, v = [], [], []
            for j, x in enumerate(cols):
                val = x[idx] * w
                nz = val != 0
                r.append(row[self.ev[idx[nz]]])
                c.append(k_of[idx[nz]] * nc + j)
                v.append(val[nz])
            m = sparse.coo_matrix((np.concatenate(v), (np.concatenate(c), np.concatenate(r))), shape=(len(u) * nc, ncl)).tocsr()
            return m
        mt, mc = table(in_t, n_ut), table(in_c, n_uc)
        member = sparse.csr_matrix((np.ones(len(u)), (np.arange(len(u)), g_of)), shape=(len(u), max(n_groups, 1)))

        def solve(t, c):
            """t, c: (cells, columns, replicates)."""
            with np.errstate(divide='ignore', invalid='ignore'):
                n_t, n_c = t[:, 0], c[:, 0]
                sup = (n_t > 0) & (n_c > 0)
                scale = np.where(sup, n_t / n_c, 0.0)
                rf = np.where(c[:, 1] > 0, t[:, 1] / (scale * c[:, 1]), 1.0)
                ro = np.where(c[:, 2] > 0, t[:, 2] / (scale * c[:, 2]), 1.0)
                rf, ro = (np.where(np.isfinite(x), np.clip(x, 1 / clip, clip) if clip else x, 1.0) for x in (rf, ro))
                add = lambda x: np.asarray(member.T @ np.where(sup, x, 0.0))          # (groups, replicates)
                out = {'n': add(n_t), 'n_all': np.asarray(member.T @ n_t)}
                out['F_cf'] = np.stack([add(scale * c[:, 3 + i] * rf) for i in range(p)], 1)
                out['O_cf'] = np.stack([add(scale * c[:, 3 + p + i] * ro) for i in range(p)], 1)
                out['F_ob'] = np.stack([add(t[:, 3 + i]) for i in range(p)], 1)
                out['O_ob'] = np.stack([add(t[:, 3 + p + i]) for i in range(p)], 1)
                if counts:
                    out['kept_t'], out['kept_c'], out['only_c'] = add(t[:, 3 + 2 * p]), add(scale * c[:, 3 + 2 * p]), add(scale * c[:, 4 + 2 * p])
            return out
        one = lambda m: np.asarray(m.sum(1)).reshape(len(u), nc, 1)
        point = {k: v[..., 0] for k, v in solve(one(mt), one(mc)).items()}
        boot = {k: [] for k in point}
        for kt, kc in batches():
            for k, v in solve((mt @ kt.T).reshape(len(u), nc, -1), (mc @ kc.T).reshape(len(u), nc, -1)).items():
                boot[k].append(np.moveaxis(v, -1, 0))
        return Flows(point, {k: np.concatenate(v) for k, v in boot.items()} if nboot else None, cmp['counts'] | {'cells': int(len(u))})

    def weekly(self, expr):
        """Weekly flow of each author, (authors, weeks); expr: SQL over f (relay), d (no recorded intermediary), k (accounts already used), n (new ones)."""
        r = self.con.execute(f"""SELECT sid, w, CAST({expr} AS INTEGER) AS y FROM read_parquet('{self.work / 'eaw.parquet'}')
                                 WHERE sid IN (SELECT sid FROM read_parquet('{self.work / 'ea.parquet'}') WHERE {self.which}) AND {expr} > 0""").fetchnumpy()
        out = np.zeros((len(self.sid), W1 - W0), np.uint16)
        out[np.searchsorted(self.sid, np.asarray(r['sid'])), np.asarray(r['w']).astype(np.int64) - W0] = np.asarray(r['y'])
        return out


class Flows:
    """Flows observed and expected, with their bootstrap replicates; the quantities of the paper are ratios of them."""

    def __init__(self, point, boot, counts):
        self.point, self.boot, self.counts = point, boot, counts

    def merged(self, to, n):
        """The groups g summed into the groups to[g]; -1 leaves a group out."""
        def add(x, ax):
            out = np.zeros(x.shape[:ax] + (n,) + x.shape[ax + 1:])
            for g, t in enumerate(to):
                if t >= 0:
                    out[(slice(None),) * ax + (t,)] += x[(slice(None),) * ax + (g,)]
            return out
        return Flows({k: add(v, 0) for k, v in self.point.items()}, {k: add(v, 1) for k, v in self.boot.items()} if self.boot else None, self.counts)

    @staticmethod
    def ratios(x, total=False):
        """total=True: all groups together."""
        s = (lambda v, ax: v.sum(ax, keepdims=True)) if total else (lambda v, ax: v)
        fc, oc, fo, oo = (s(x[k], -2) for k in ('F_cf', 'O_cf', 'F_ob', 'O_ob'))
        with np.errstate(divide='ignore', invalid='ignore'):
            out = dict(expected=fc / (fc + oc), observed=1 - (fo + oo) / (fc + oc), other_routes=oo / oc, rerouted=(oo - oc) / fc, relay_left=fo / fc)
            if 'kept_t' in x:
                kt, kc, on, n = (s(x[k], -1) for k in ('kept_t', 'kept_c', 'only_c', 'n'))
                out |= dict(authors_rerouted=(kt - kc) / on, authors_kept=kt / n, authors_kept_control=kc / n, authors_only_relay_control=on / n)
        return out

    def table(self, names=None, keys=None):
        """{'all': {...}, name of the group: {...}} with value and interval (first period only)."""
        def block(total, g=0):
            v = self.ratios(self.point, total)
            b = self.ratios(self.boot, total) if self.boot else None
            pick = lambda x, k: x[..., g] if k.startswith('authors') else x[..., g, 0]
            return {k: {'value': float(pick(v[k], k))} | ({'ci': q(pick(b[k], k)), 'sd': float(np.nanstd(pick(b[k], k)))} if b else {}) for k in v if keys is None or k in keys}
        n, n_all = self.point['n'], self.point['n_all']
        out = {'all': block(True) | self.counts | {'authors': float(n_all.sum()), 'on_support': float(n.sum() / n_all.sum())}}
        for g, name in enumerate(names or []):
            if n_all[g] > 0:
                out[name] = block(False, g) | {'authors': float(n_all[g]), 'on_support': float(n[g] / n_all[g]),
                                               'share_of_relay_flow': float(self.point['F_cf'][g, 0] / self.point['F_cf'][:, 0].sum()),
                                               'share_of_flow': float((self.point['F_cf'] + self.point['O_cf'])[g, 0] / (self.point['F_cf'] + self.point['O_cf'])[:, 0].sum())}
        return out

    def curve(self, key, total=True, g=0):
        """Value and interval of a ratio for every period."""
        v, b = self.ratios(self.point, total)[key], self.ratios(self.boot, total)[key]
        return {'value': v[g].tolist(), 'ci': q(b[:, g])}

    def corrected(self, placebo):
        """What the controls predict, multiplied route by route and group by group by observed over predicted in a comparison where nothing was removed.
        For the count of authors, the share kept by another route moves by what it moved there."""
        def one(x, y):
            out = dict(x)
            with np.errstate(divide='ignore', invalid='ignore'):
                for m in 'FO':
                    out[m + '_cf'] = x[m + '_cf'] * np.nan_to_num(y[m + '_ob'] / y[m + '_cf'], nan=1.0, posinf=1.0)
                if 'kept_c' in x:
                    out['kept_c'] = x['kept_c'] + x['n'] * np.nan_to_num((y['kept_t'] - y['kept_c']) / y['n'])
            return out
        return Flows(one(self.point, placebo.point), one(self.boot, placebo.boot), self.counts)

    def common(self, key='rerouted'):
        """One rerouted share (or authors_rerouted, by key) for all the groups: their mean with weights inverse to their variances, and the test that they are all the same (Wald, with the
        covariances of the replicates). For the groups that have flow through the relay."""
        x, b = self.ratios(self.point)[key], self.ratios(self.boot)[key]
        if not key.startswith('authors'):
            x, b = x[:, 0], b[..., 0]
        b = b[np.isfinite(b).all(1)]
        sd = np.subtract(*np.percentile(b, [84.13, 15.87], axis=0)) / 2                    # a tail of ratios does not move it
        w = sd ** -2 / (sd ** -2).sum()
        inv, one = np.linalg.inv(np.cov(b.T)), np.ones(len(x))
        d = x - (one @ inv @ x) / (one @ inv @ one)
        return {'value': float(w @ x), 'ci': q(b @ w), 'weights': w.tolist(), 'p_equal': float(chi2.sf(d @ inv @ d, len(x) - 1))}

    def arrays(self):
        """The point estimate in the first row and the replicates below, to be kept and pooled with those of another experiment."""
        return {'counts': np.array(json.dumps(self.counts))} | {k: np.concatenate([v[None], self.boot[k]]).astype(np.float32) for k, v in self.point.items()}

    @classmethod
    def of(cls, x):
        z = {k: v.astype(np.float64) for k, v in x.items() if k != 'counts'}
        return cls({k: v[0] for k, v in z.items()}, {k: v[1:] for k, v in z.items()}, json.loads(str(x['counts'])))


def keep(path, flows):
    """{label: Flows} in one file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez(path, **{f'{label}//{k}': v for label, fl in flows.items() for k, v in fl.arrays().items()})


def kept(path):
    z, out = np.load(path), {}
    for f in z.files:
        label, k = f.split('//')
        out.setdefault(label, {})[k] = z[f]
    return {label: Flows.of(x) for label, x in out.items()}


def pooled(parts, paired=False):
    """Two experiments as one set of pairs: their flows are added, so expected, observed and rerouted keep adding up. The relays that vanish are different
    ones in each experiment, so their replicates are independent and are shuffled before adding them; paired=True when both used the same draws of receivers."""
    n, rng = min(len(x.boot['n']) for x in parts), np.random.default_rng(SEED)
    order = [np.arange(n) if paired or i == 0 else rng.permutation(n) for i in range(len(parts))]
    return Flows({k: sum(x.point[k] for x in parts) for k in parts[0].point}, {k: sum(x.boot[k][o] for x, o in zip(parts, order)) for k in parts[0].boot},
                 {k: sum(x.counts[k] for x in parts) for k in parts[0].counts if k in ('pairs', 'controls', 'relays')})
