"""Figures of the manuscript on disappearing relays (paper/), from the result files in results/.

Palette: first three slots of the validated reference palette (blue, orange, aqua), one entity each in every figure:
pairs whose relay is gone, control pairs of the same receiver, pairs whose relay disappears later (at placebo dates).
  python code/paper3_figures.py [en|es]      en -> paper/figures/*.pdf and .png     es -> results/figures_es/*.png
"""
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, Rectangle  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
R = HERE / 'results'
LANG = sys.argv[1] if len(sys.argv) > 1 else 'en'
OUT = HERE / 'paper/figures' if LANG == 'en' else R / 'figures_es'
GONE, SAME, LATER = '#257de0', '#f47230', '#00b894'
INK, SOFT, GRID = '#191919', '#666666', '#e4e4e4'
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 8.5, 'axes.edgecolor': '#9a9a9a', 'axes.linewidth': 0.7, 'xtick.color': SOFT, 'ytick.color': SOFT,
                     'axes.labelcolor': INK, 'text.color': INK, 'axes.spines.top': False, 'axes.spines.right': False, 'pdf.fonttype': 42})
T = {
    'en': dict(dep='Departures', tak='Takedowns', gone='relay gone', same='same receiver, relay that stays', later='relay disappears later', weeks='weeks from the date',
               flow="reposts of the relay's authors, any route\n(mean of the baseline = 1)", rel='observed over expected\nhad the relay stayed', exp='if nothing is rerouted', win='authors are\nchosen in\nthis window',
               x3='loss expected if nothing is rerouted', y3='loss observed', diag='nothing rerouted', flat='everything rerouted', all='all authors', only='authors who came\nonly through the relay', pairs='pairs', relays='relays',
               reps='counting reposts', auth='counting authors', back='share of what the relay would have brought that arrives by another route', nothing='nothing\ncomes back', every='everything\ncomes back', plac12='placebo: nothing is gone',
               rows=['All the authors', 'Only through the relay', 'once', 'twice or more', 'without adult content', 'with adult content', 'pairs under 40 reposts', 'pairs with 40 to 149', 'pairs with 150 or more', 'each pair the same'],
               xs='week in which the receiver first uses the account', ys='first uses of a new account shared\nby receivers, per 100 relays', plac='placebo date', gonebar='relay gone',
               dec='.', author='author', relay='relay', receiver='receiver', other='another\naccount', new='account new to\nthe receiver',
               d_def='definition window:\n10+ reposts by the relay', d_pre='before', d_post='after', d_date='the relay\ndisappears', d_direct='without intermediary', wk='weeks'),
    'es': dict(dep='Bajas', tak='Retiradas', gone='sin el repetidor', same='mismo receptor, repetidor que sigue', later='repetidor que desaparece después', weeks='semanas desde la fecha',
               flow='reposts de los autores, cualquier ruta\n(media de las 4 semanas previas = 1)', rel='observado sobre lo esperado\nsi el repetidor siguiera', exp='si no se desvía nada', win='aquí se\neligen los\nautores',
               x3='pérdida esperada si no se desvía nada', y3='pérdida observada', diag='no se desvía nada', flat='se desvía todo', all='todos los autores', only='autores que llegaban\nsolo por el repetidor', pairs='pares', relays='repetidores',
               reps='contando reposts', auth='contando autores', back='parte de lo que habría traído el repetidor que llega por otra ruta', nothing='no vuelve\nnada', every='vuelve\ntodo', plac12='placebo: no desaparece nadie',
               rows=['Todos los autores', 'Solo por el repetidor', 'una vez', 'dos o más', 'sin contenido adulto', 'con contenido adulto', 'pares de menos de 40 reposts', 'pares de 40 a 149', 'pares de 150 o más', 'cada par pesa igual'],
               xs='semana en que el receptor estrena la cuenta', ys='estrenos de una cuenta nueva compartida\npor receptores, por 100 repetidores', plac='fecha placebo', gonebar='sin el repetidor',
               dec=',', author='fuente', relay='repetidor', receiver='receptor', other='otra\ncuenta', new='cuenta nueva\npara el receptor',
               d_def='ventana de definición:\n10+ reposts por él', d_pre='antes', d_post='después', d_date='desaparece\nel repetidor', d_direct='sin intermediario', wk='semanas')}[LANG]
num = lambda v, n=0: f'{v:,.{n}f}' if LANG == 'en' else f'{v:,.{n}f}'.replace(',', '§').replace('.', ',').replace('§', '.')
load = lambda p: json.loads((R / p).read_text())


def save(fig, name):
    OUT.mkdir(parents=True, exist_ok=True)
    if LANG == 'en':
        fig.savefig(OUT / f'{name}.pdf', bbox_inches='tight')
    fig.savefig(OUT / f'{name}.png', dpi=200, bbox_inches='tight')
    plt.close(fig)


def design():
    fig, ax = plt.subplots(1, 2, figsize=(7.6, 2.6), gridspec_kw={'width_ratios': [1.0, 1.0], 'wspace': 0.04})
    a = ax[0]
    a.set_xlim(0, 10)
    a.set_ylim(-0.2, 6.2)
    a.set_aspect('equal')
    a.axis('off')
    pos = {'author': (1.1, 3), 'relay': (5, 5.0), 'other': (5, 1.0), 'receiver': (8.9, 3)}
    face = {'author': '#ffffff', 'relay': GONE, 'other': '#ffffff', 'receiver': '#ffffff'}
    for k, (x, y) in pos.items():
        a.add_patch(plt.Circle((x, y), 0.98, facecolor=face[k], edgecolor=GONE if k == 'relay' else INK, lw=1.1, zorder=3))
        a.text(x, y, T[k], ha='center', va='center', fontsize=6.6, color='#ffffff' if k == 'relay' else INK, zorder=4)

    def arrow(p, q, **kw):
        a.add_patch(FancyArrowPatch(p, q, arrowstyle='-|>', mutation_scale=9, shrinkA=19, shrinkB=19, lw=1.3, zorder=2, **kw))
    arrow(pos['author'], pos['relay'], color=GONE)
    arrow(pos['relay'], pos['receiver'], color=GONE)
    arrow(pos['author'], pos['receiver'], color=SOFT)
    arrow(pos['author'], pos['other'], color=SOFT)
    arrow(pos['other'], pos['receiver'], color=SOFT)
    a.text(5, 3.1, T['d_direct'], ha='center', va='bottom', fontsize=6.6, color=SOFT)
    a.text(7.25, 4.35, '$F$', fontsize=10, color=INK)
    a.text(7.25, 1.15, '$O$', fontsize=10, color=INK)
    b = ax[1]
    b.set_xlim(-0.6, 24.6)
    b.set_ylim(0, 4)
    b.axis('off')
    edge = [0, 11.5, 15.5, 24]                                     # drawn wider or narrower than their real length
    for x0, x1, lab, col in ((edge[0], edge[1], T['d_def'], '#dfe9f7'), (edge[1], edge[2], T['d_pre'], '#b9d3f3'), (edge[2], edge[3], T['d_post'], '#efefef')):
        b.add_patch(Rectangle((x0 + 0.08, 1.45), x1 - x0 - 0.16, 1.0, facecolor=col, edgecolor='none'))
        b.text((x0 + x1) / 2, 1.95, lab, ha='center', va='center', fontsize=6.6)
    b.plot([edge[2]] * 2, [1.2, 2.85], color=GONE, lw=1.6)
    b.text(edge[2], 2.95, T['d_date'], ha='center', va='bottom', fontsize=6.8)
    for x, lab in zip(edge, ('−26', '−4', '0', '+12')):
        b.text(x, 1.05, lab, ha='center', va='top', fontsize=6.8, color=SOFT)
    b.text(12, 0.55, T['wk'], ha='center', va='top', fontsize=6.8, color=SOFT)
    save(fig, 'fig_design')


def curves():
    """Top: weekly flow of the pairs whose relay goes, and what the matched controls say it would have been. Bottom: one over the other, for all the authors and
    for those who had come only through the relay, by blocks of four weeks; the level if nothing is rerouted comes from the same estimate."""
    fig, ax = plt.subplots(2, 2, figsize=(7.4, 5.0), gridspec_kw={'height_ratios': [1, 1.05], 'hspace': 0.42, 'wspace': 0.12})
    blocks = ['-12 to -9', '-8 to -5', '-4 to -1', '0 to 3', '4 to 7', '8 to 11']
    for j, (k, x) in enumerate((('dep', 'departures'), ('tak', 'takedowns'))):
        d, m = load(f'{x}_weeks.json'), load(f'{x}_main.json')
        w = np.array(d['weeks'])
        base = (w >= -4) & (w < 0)
        a = ax[0, j]
        a.axvspan(-12.5, -4.5, color='#f4f4f4', lw=0)
        for c, col, lab in (('L', LATER, T['later']), ('A', SAME, T['same'])):
            y = np.array(d[c]['all']['control_flow'])
            a.plot(w, y / y[base].mean(), color=col, lw=1.6, label=lab)
        y = np.array(d['A']['all']['treated_flow'])
        a.plot(w, y / y[base].mean(), color=GONE, lw=2.1, label=T['gone'])
        a.axvline(-0.5, color=SOFT, lw=0.8, ls=(0, (2, 2)))
        a.set_ylim(0.6, 1.5)
        a.set_xlim(-12.5, 11.5)
        n = m['A']['by_class']['all']
        a.set_title(f"{T[k]}: {num(n['pairs'])} {T['pairs']}, {num(n['relays'])} {T['relays']}", loc='left', fontsize=9)
        a.text(-12.2, 0.64, T['win'], fontsize=6.8, color=SOFT, va='bottom')
        a.set_xlabel(T['weeks'])
        a.grid(axis='y', color=GRID, lw=0.6)
        a.set_axisbelow(True)
        b = ax[1, j]
        at = {'all': 0, 'only through the relay': 1}
        for g, row in at.items():
            for c, col, dx in (('A', SAME, -0.17), ('L', LATER, 0.17)):
                for i, t in enumerate(blocks[3:]):
                    v = d[c][g]['blocks'][t]
                    xx = row * 3.7 + i + dx
                    b.vlines(xx, 1 - v['observed']['ci'][1], 1 - v['observed']['ci'][0], color=col, lw=1.6)
                    b.plot(xx, 1 - v['observed']['value'], 'o', color=col, ms=5, mec='white', mew=0.8)
                    b.plot([xx - 0.15, xx + 0.15], [1 - v['expected']['value']] * 2, color=INK, lw=1.4, label=T['exp'] if (row, i, c) == (0, 0, 'A') else None)
        b.axhline(1, color=INK, lw=0.7)
        b.plot([2.85] * 2, [0.56, 1.235], color='#c9c9c9', lw=0.9)
        b.set_xticks([0, 1, 2, 3.7, 4.7, 5.7])
        b.set_xticklabels(['0–3', '4–7', '8–11'] * 2)
        b.set_xlabel(T['weeks'])
        b.text(1, 1.135, T['all'], ha='center', fontsize=7.6)
        b.text(4.7, 1.135, T['only'], ha='center', fontsize=7.6)
        b.set_ylim(0.44, 1.235)
        b.set_xlim(-0.55, 6.25)
        b.grid(axis='y', color=GRID, lw=0.6)
        b.set_axisbelow(True)
        b.yaxis.set_major_formatter(lambda v, p: f'{100 * v:.0f} %')
    ax[0, 0].set_ylabel(T['flow'])
    ax[1, 0].set_ylabel(T['rel'])
    ax[0, 1].tick_params(labelleft=False)
    ax[1, 1].tick_params(labelleft=False)
    if LANG == 'es':
        for a in ax[0]:
            a.yaxis.set_major_formatter(lambda v, p: num(v, 1))
    ax[1, 0].legend(frameon=False, fontsize=7.4, loc='lower left', bbox_to_anchor=(-0.01, -0.02))
    h, l = ax[0, 0].get_legend_handles_labels()
    fig.legend(h[::-1], l[::-1], loc='upper center', ncol=3, frameon=False, fontsize=8, bbox_to_anchor=(0.51, 0.99))
    save(fig, 'fig_curves')


def dose():
    groups = ['only through the relay, once', 'only through the relay, 2+ times', '50 % or more', '25 to 50 %', '10 to 25 %', 'under 10 %']
    lab = {'en': ['only the relay, once', 'only the relay, 2+ times', '50 % or more', '25–50 %', '10–25 %', 'under 10 %'],
           'es': ['solo el repetidor, 1 vez', 'solo por él, 2+ veces', '50 % o más', '25–50 %', '10–25 %', 'menos del 10 %']}[LANG]
    src = {'dep': load('departures_main.json'), 'tak': load('takedowns_main.json')}
    fig, ax = plt.subplots(1, 2, figsize=(7.4, 3.35), sharey=True, gridspec_kw={'wspace': 0.08})
    for j, k in enumerate(('dep', 'tak')):
        a = ax[j]
        a.plot([0, 0.75], [0, 0.75], color=INK, lw=0.8)
        a.axhline(0, color=INK, lw=0.8, ls=(0, (2, 2)))
        for ctl, col, dx, name in (('L', LATER, 0.0, T['later']), ('A', SAME, 0.0, T['same'])):
            g = src[k][ctl]['by_share']
            x = np.array([g[n]['expected']['value'] for n in groups])
            y = np.array([g[n]['observed']['value'] for n in groups])
            lo = np.array([g[n]['observed']['ci'][0] for n in groups])
            hi = np.array([g[n]['observed']['ci'][1] for n in groups])
            a.vlines(x + dx, lo, hi, color=col, lw=1.5, alpha=0.85)
            a.plot(x + dx, y, 'o', color=col, ms=5.2, mec='white', mew=0.8, label=name)
            if ctl == 'A':
                for n, xx, yy, l in zip(groups, x, y, lab):
                    if xx > 0.3:
                        a.annotate(l, (xx, yy), xytext=(-7, 3), textcoords='offset points', fontsize=6.8, color=SOFT, ha='right')
        a.set_xlim(-0.01, 0.72)
        a.set_ylim(-0.13, 0.78)
        a.set_title(T[k], loc='left', fontsize=9)
        a.set_xlabel(T['x3'])
        a.grid(color=GRID, lw=0.6)
        a.set_axisbelow(True)
        a.text(0.285, 0.315, T['diag'], fontsize=7, color=INK, ha='right', va='bottom')
        a.text(0.71, -0.02, T['flat'], fontsize=7, color=INK, ha='right', va='top')
        for ax_ in (a.xaxis, a.yaxis):
            ax_.set_major_formatter(lambda v, p: f'{100 * v:.0f} %'.replace('-', '−'))
    ax[0].set_ylabel(T['y3'])
    h, l = ax[0].get_legend_handles_labels()
    ax[0].legend(h[::-1], l[::-1], frameon=False, fontsize=7.2, loc='upper left', bbox_to_anchor=(0.0, 0.99), handletextpad=0.3)
    save(fig, 'fig_dose')


def successors():
    s = load('successors.json')
    fig, ax = plt.subplots(1, 2, figsize=(7.2, 2.7), sharey=True, gridspec_kw={'wspace': 0.07})
    for j, (k, x) in enumerate((('dep', 'departures'), ('tak', 'takedowns'))):
        a = ax[j]
        c, v = s[x], s[x]['first_use_of_shared']
        w = np.array(v['weeks'])
        a.bar(w, v['gone'], width=0.72, color=GONE, lw=0, label=T['gonebar'], zorder=2)
        a.vlines(w, v['gone_ci'][0], v['gone_ci'][1], color=INK, lw=0.8, zorder=3)
        a.plot(w, v['placebo'], '-o', color=LATER, lw=1.6, ms=3.6, mec='white', mew=0.6, label=T['plac'], zorder=4)
        a.set_title(f"{T[k]}: {num(c['two or more receivers adopt the same new account']['all']['relays_gone'])} {T['relays']}", loc='left', fontsize=9)
        a.set_xticks([-4, 0, 4, 8])
        a.grid(axis='y', color=GRID, lw=0.6)
        a.set_axisbelow(True)
        a.set_xlim(-4.7, 11.7)
        a.set_ylim(0, 42)
        a.annotate(num(v['gone'][4], 1), (0, v['gone_ci'][1][4]), xytext=(0, 2), textcoords='offset points', ha='center', fontsize=7.6)
    ax[0].set_ylabel(T['ys'])
    fig.supxlabel(T['xs'], fontsize=8.5, y=-0.06)
    ax[1].legend(frameon=False, fontsize=7.6, loc='upper right')
    save(fig, 'fig_successors')


def returned():
    """Share of what the relay would have brought that arrives by another route, both experiments together, beside the same estimate where nothing is gone."""
    t = load('together.json')
    only, once, twice = 'only through the relay', 'only through the relay, once', 'only through the relay, 2+ times'
    cut = 'each pair the same, bursts cut'
    rows = [(t[c]['by_class']['all'], t[c]['by_class'][only], t[c]['by_share'][once], t[c]['by_share'][twice], t[f'adult authors|{c}'][f'{only}, no adult content'], t[f'adult authors|{c}'][f'{only}, adult content'],
             *(t[f'volume|{v}'][only][k] for k in ('under 40 reposts', '40 to 149', '150 or more')), t['checks'][k_pair][only])
            for c, v, k_pair in (('A', 'T-A', f'{cut}|T-A'), ('placebo', 'L-B', f'placebo, twelve weeks, {cut}|L-B'))]
    at = np.array([0, 1.25, 2.25, 3.25, 4.4, 5.4, 6.55, 7.55, 8.55, 9.7])
    fig, ax = plt.subplots(1, 2, figsize=(7.4, 3.9), sharey=True, gridspec_kw={'wspace': 0.06})
    for a, key, name in zip(ax, ('rerouted', 'authors_rerouted'), (T['reps'], T['auth'])):
        a.axvline(0, color=INK, lw=0.8)
        a.axvline(1, color=INK, lw=0.8, ls=(0, (2, 2)))
        for vals, col, dy, lab, ms in ((rows[1], LATER, 0.2, T['plac12'], 4.2), (rows[0], GONE, -0.14, T['gone'], 5.4)):
            for y, v in zip(at, vals):
                a.plot([max(v[key]['ci'][0], -1.12), min(v[key]['ci'][1], 1.5)], [y + dy] * 2, color=col, lw=1.6 if col == GONE else 1.2, solid_capstyle='butt')
                a.plot(v[key]['value'], y + dy, 'o', color=col, ms=ms, mec='white', mew=0.7, label=lab if y == 0 else None)
        a.set_xlim(-1.12, 1.5)
        a.set_ylim(10.3, -1.35)
        a.set_title(name, loc='left', fontsize=9)
        a.text(0.02, -0.55, T['nothing'], fontsize=6.8, color=SOFT, va='bottom', linespacing=0.95)
        a.text(1.02, -0.55, T['every'], fontsize=6.8, color=SOFT, va='bottom', linespacing=0.95)
        a.grid(axis='x', color=GRID, lw=0.6)
        a.set_axisbelow(True)
        a.set_xticks([-1, -0.5, 0, 0.5, 1])
        a.xaxis.set_major_formatter(lambda v, p: f'{100 * v:.0f} %'.replace('-', '−'))
        a.tick_params(axis='y', length=0)
    ax[0].set_yticks(at)
    ax[0].set_yticklabels(T['rows'])
    for i, l in enumerate(ax[0].get_yticklabels()):
        l.set_color(INK if i < 2 else SOFT)                                  # the rows in grey are parts of the second one
        l.set_fontsize(8 if i < 2 else 7.4)
    fig.supxlabel(T['back'], fontsize=8.5, y=-0.02)
    h, l = ax[0].get_legend_handles_labels()
    fig.legend(h[::-1], l[::-1], loc='upper center', ncol=2, frameon=False, fontsize=8, bbox_to_anchor=(0.51, 1.0))
    save(fig, 'fig_returned')


if __name__ == '__main__':
    for f in (design, curves, dose, returned, successors):
        try:
            f()
            print(f.__name__, 'ok', flush=True)
        except FileNotFoundError as ex:
            print(f.__name__, 'waiting for', ex.filename, flush=True)
