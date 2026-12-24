"""Numbers of the manuscript on disappearing relays: one LaTeX macro per number in paper/numbers.tex, and its tables.

Everything is read from the result files in results/ and from the records of the extraction steps. A missing
value prints as a bold ?? so that it cannot pass unnoticed. Raw values in paper/numbers.json.

Prefixes: X departures, T takedowns, C both combined. Suffix L: against pairs whose relay disappears later; without it, against
other relays of the same receiver. CI: the interval of the macro of the same name; Hi, Lo: one end of it.
"""
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
R, P, OUT = HERE / 'results', HERE / 'records', HERE / 'paper'
sys.path.insert(0, str(Path(__file__).resolve().parent))
from removal_matched import CLASSES, SHARES, STEPS  # noqa: E402

ONLY, NAME, LABEL = CLASSES[0], {'X': 'departures', 'T': 'takedowns'}, {'X': 'Departures', 'T': 'Takedowns'}


def load(p):
    return json.loads(p.read_text()) if p.exists() else None


def get(d, *path):
    for k in path:
        if d is None:
            return None
        d = d.get(k) if isinstance(d, dict) else d[k] if isinstance(d, list) and isinstance(k, int) and -len(d) <= k < len(d) else None
    return d


minus = lambda s: (s[1:] if s.startswith('-') and not s.strip('-0.') else s).replace('-', '$-$')      # no «minus zero»
fint = lambda v: f'{int(round(v)):,}'.replace(',', '{,}')
pct = lambda n=1: (lambda v: minus(f'{100 * v:.{n}f}') + '\\,\\%')
num = lambda n=1: (lambda v: minus(f'{v:.{n}f}'))
pts = lambda n=1: (lambda v: minus(f'{100 * v:.{n}f}'))
ci = lambda n=1, unit='\\,\\%': (lambda v: f"{minus(f'{100 * v[0]:.{n}f}')} to {minus(f'{100 * v[1]:.{n}f}')}{unit}")
cir = lambda n=2: (lambda v: f"{minus(f'{v[0]:.{n}f}')} to {minus(f'{v[1]:.{n}f}')}")
month = lambda m: ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'][int(m[5:]) - 1] + ' ' + m[:4]
WORDS = {2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six', 7: 'seven', 8: 'eight', 9: 'nine', 10: 'ten', 11: 'eleven', 12: 'twelve'}
M = {}


def put(key, value, fmt):
    bad = value is None or (isinstance(value, float) and not math.isfinite(value)) or (isinstance(value, list) and any(x is None or not math.isfinite(x) for x in value))
    M[key] = {'raw': value, 'tex': '\\textbf{??}' if bad else fmt(value)}


def pair(key, v, n=1, fmt=pct, fci=ci):
    put(key, get(v, 'value'), fmt(n))
    put(key + 'CI', get(v, 'ci'), fci(n))
    put(key + 'Lo', get(v, 'ci', 0), fmt(n))
    put(key + 'Hi', get(v, 'ci', 1), fmt(n))


def data_numbers():
    PI, EX, XE, LA = load(HERE / 'records/pilot/removal_pilot.json'), load(P / 'extract.json'), load(P / 'extract_exits.json'), load(P / 'labels.json')
    SL, V = load(P / 'slim.json'), load(R / 'via.json')
    put('NReposts', get(SL, 'rows'), fint)
    put('NVia', get(SL, 'with_via'), fint)
    put('NViaShare', get(SL, 'with_via') / get(SL, 'rows') if SL else None, pct(1))
    put('NRepos', get(EX, 'accounts_by_status', 'done|-'), fint)
    put('KnownAccounts', get(EX, 'accounts_known') / 1e6 if EX else None, num(1))
    put('GoneTrans', get(PI, 'transmissions_through_vanished_accounts'), fint)
    put('GoneReceivers', get(PI, 'receivers_involved'), fint)
    put('GoneRelays', sum(v['relays'] for v in PI['by_reason'].values()) if PI else None, fint)
    put('TakenDown', get(PI, 'by_reason', 'takedown', 'relays'), fint)
    put('TakenDated', get(PI, 'by_reason', 'takedown', 'relays_with_takedown_label_date'), fint)
    put('TakenUndated', get(LA, 'undated', 'relays'), fint)
    put('LeftCand', sum(get(XE, 'candidate_relays').values()) if XE else None, fint)
    put('LeftBusy', sum(get(XE, 'relays_busy_until_the_end').values()) if XE else None, fint)
    # the field via
    share = lambda b: b['with_via'] / b['reposts']
    wk = {w: v / n for w, n, v in get(V, 'weeks') or []}                          # weeks from 1 June 2025; the last one is not complete
    later = [v for w, v in wk.items() if 1 <= w < max(wk)] if wk else None
    put('ViaWeekOne', wk.get(0), pct(0))
    put('ViaWeekTwo', wk.get(1), pct(0))
    put('ViaMin', min(later) if later else None, pct(0))
    put('ViaMax', max(later) if later else None, pct(0))
    u, k = get(V, 'users'), get(V, 'kinds')
    put('ViaNeverUsers', u['never_wrote_it'] / u['accounts'] if u else None, pct(1))
    put('ViaNeverReposts', u['reposts_of_those'] / u['reposts'] if u else None, pct(1))
    put('ViaMedianUser', get(u, 'share_with_via_p5_p25_p50_p75_p95', 2), pct(0))
    put('ViaFrontierShare', k['2']['with_via'] / sum(x['with_via'] for x in k.values()) if k else None, pct(0))
    put('ViaFrontierRate', share(k['2']) if k else None, pct(0))
    put('ViaMemberRate', share(k['1']) if k else None, pct(0))
    put('NMembers', get(V, 'crawl', 'members'), fint)
    put('NFrontier', get(V, 'crawl', 'frontier'), fint)


TOLD = (('expected', 'Exp', 1), ('observed', 'Obs', 1), ('other_routes', 'Other', 1), ('rerouted', 'Rep', 0), ('authors_rerouted', 'Src', 0))
ROUTE = (('no recorded intermediary', 'Direct'), ('accounts already used', 'Known'), ('accounts new to the receiver', 'New'), ('known routes together', 'Old'))
CORR = {'A': 'T-A corrected by L-B', 'L': 'T-L corrected by A-B'}


def told(key, s, v):
    """key: prefix and tag of the macros; s: suffix of the group of controls."""
    for k, t, n in TOLD:
        pair(f'{key}{t}{s}', get(v, k), n)


SPECS = (('placebo, four weeks before', 'Base'), ('placebo, four weeks before, also by week of the last repost', 'BaseRec'), ('each pair the same', 'PairEq'), ('each pair the same, bursts cut', 'PairCut'),
         ('matched on the definition window only', 'DefOnly'), ('controls still there at the crawl', 'Alive'), ('unmatched, in units of the four weeks before', 'Raw'), ('finer steps', 'Fine'), ('without the limit on the scale', 'NoClip'),
         ('also by week of the last repost', 'Rec'), ('also by quarter', 'Quarter'), ('also by whole or short window', 'Window'), ('dates up to January 2026', 'Early'), ('dates from February 2026', 'Late'))
HABITS = (('receiver under 100 reposts a week', 'Low'), ('receiver with 100 or more', 'High'))
SIZES = (('under 40 reposts', 'VolA'), ('40 to 149', 'VolB'), ('150 or more', 'VolC'), ('under 20 reposts', 'VolFineA'), ('400 or more', 'VolFineF'))


def checks_of(x, s, c, checks):
    """Placebo in the four weeks before and other specifications, against the controls c."""
    for lab, tag in SPECS:
        v = get(checks, f'{lab}|T-{c}')
        for g, t2 in (('all', ''), (ONLY, 'Only')):
            for k, t in (('expected', 'Exp'), ('observed', 'Obs'), ('relay_left', 'Relay'), ('other_routes', 'Other')):
                pair(f'{x}{tag}{t2}{t}{s}', get(v, g, k))
            pair(f'{x}{tag}{t2}Rep{s}', get(v, g, 'rerouted'), 0)
            pair(f'{x}{tag}{t2}Src{s}', get(v, g, 'authors_rerouted'), 0)


def placebos_of(x, checks, routes, volume):
    """Twelve weeks without a disappearance, and the relays that stay."""
    for lab, tag in (('placebo, twelve weeks|L-B', 'Plac'), ('placebo, four weeks before|L-B', 'BasePlac'), ('placebo, twelve weeks, each pair the same, bursts cut|L-B', 'PlacPair'),
                     ('placebo, twelve weeks, matched on the definition window only|L-B', 'PlacDef'), ('placebo, twelve weeks, unmatched, in units of the four weeks before|L-B', 'PlacRaw'), ('also by quarter|L-B', 'PlacQuarter'), ('also by whole or short window|L-B', 'PlacWindow'),
                     ('spillover|A-B', 'Spill')):
        for g, t2 in (('all', ''), (ONLY, 'Only')):
            v = get(checks, lab, g)
            for k, t in (('observed', 'Obs'), ('other_routes', 'Other'), ('relay_left', 'Relay')):
                pair(f'{x}{tag}{t2}{t}', get(v, k), 1 if k == 'observed' else 0)
            pair(f'{x}{tag}{t2}Rep', get(v, 'rerouted'), 0)
            pair(f'{x}{tag}{t2}Src', get(v, 'authors_rerouted'), 0)
    v = get(checks, 'spillover, change at the date|A-B', 'relay_left')
    for k, t in (('before', 'Before'), ('after', 'After'), ('change', 'Change')):
        pair(f'{x}Spill{t}', get(v, k), 0)
    for k, t in ROUTE:
        pair(f'{x}PlacRoute{t}', get(routes, 'all', k, 'excess_over_relay_flow'), 0)
        pair(f'{x}PlacRoute{t}Level', get(routes, 'all', k, 'ratio_to_expected'))
    for k, t in SIZES:
        pair(f'{x}Plac{t}OnlyRep', get(volume if 'Fine' not in t else None, ONLY, k, 'rerouted'), 0)


def volume_of(x, s, three, six, placebo, pairs):
    """Pairs by how much the receiver reposts of these authors."""
    n = get(pairs, 'all')
    for k, t in SIZES:
        v = six if 'Fine' in t else three
        told(f'{x}{t}', s, get(v, 'all', k))
        told(f'{x}{t}Only', s, get(v, ONLY, k))
        put(f'{x}{t}Flow{s}', get(v, 'all', k, 'share_of_flow'), pct(0))
        put(f'{x}{t}Pairs', get(pairs, k) / n if n else None, pct(0))
        w = get(v, 'relay_flow_expected', k)
        put(f'{x}{t}Brought{s}', w / pairs[k] if w and pairs else None, num(1))
    prob = lambda v: num(2)(v) if v >= 0.01 else num(3)(v)
    for v, t in ((three, 'VolP'), (six, 'VolFineP')):
        put(f'{x}{t}{s}', get(v, f'one_value, {ONLY}', 'p_equal'), prob)
        put(f'{x}{t}Src{s}', get(v, f'one_value, authors, {ONLY}', 'p_equal'), prob)
    put(f'{x}PlacVolP', get(placebo, f'one_value, {ONLY}', 'p_equal'), prob)


def habit_of(x, s, v):
    """Authors who came only through the relay, by the volume of the pair and by how much the receiver reposts in total."""
    for h, t in HABITS:
        told(f'{x}{t}Only', s, get(v, h))
        for k, u in SIZES[:3]:
            told(f'{x}{u}{t}Only', s, get(v, f'{k}, {h}'))


def common(x, s, main, net, routes, net_routes, follows, adult):
    """What is given alike for the departures, the takedowns and the two together."""
    put(f'{x}ShareP{s}', get(main, 'one_value', 'p_equal'), num(2))
    b, o = get(main, 'by_class', 'all'), get(main, 'by_class', ONLY)
    for k in ('Pairs', 'Relays', 'Receivers', 'Authors'):
        put(f'{x}{k}{s}', get(b, k.lower()), fint)
    told(x, s, b)
    for g, tag in ((ONLY, 'Only'), (SHARES[0], 'Once'), (SHARES[1], 'Twice'), (SHARES[2], 'Half'), (SHARES[4], 'Tenth')):
        v = get(main, 'by_class' if g == ONLY else 'by_share', g)
        told(x + tag, s, v)
        put(f'{x}{tag}ShareOfRelayFlow{s}', get(v, 'share_of_relay_flow'), pct(0))
        put(f'{x}{tag}Authors{s}', get(v, 'authors'), fint)
        put(f'{x}{tag}ShareOfAuthors{s}', get(v, 'authors') / get(b, 'authors') if v else None, pct(0))
    for k, t in (('authors_kept', 'Kept'), ('authors_kept_control', 'KeptC'), ('authors_only_relay_control', 'OnlyRelayC')):
        put(f'{x}{t}{s}', get(o, k, 'value'), pct(1))
    for g, tag in (('all', ''), (ONLY, 'Only'), (SHARES[0], 'Once'), (SHARES[1], 'Twice')):
        told(f'{x}Net{tag}', s, get(net, g))
    for r, pre in ((routes, 'Route'), (net_routes, 'NetRoute')):
        for g, tag in ((ONLY, 'Only'), ('all', '')):
            for k, t in ROUTE:
                pair(f'{x}{pre}{t}{tag}{s}', get(r, g, k, 'excess_over_relay_flow'), 0)
                pair(f'{x}{pre}{t}{tag}Level{s}', get(r, g, k, 'ratio_to_expected'))
    v = get(follows, 'all')
    pair(f'{x}Follow{s}', get(v, 'start_to_follow'), 2)
    pair(f'{x}FollowC{s}', get(v, 'in_the_controls'), 2)
    pair(f'{x}FollowRatio{s}', get(v, 'ratio'), 2, num, cir)
    for k, tag in (('authors without adult content', 'NonAdult'), (f'{ONLY}, no adult content', 'NonAdultOnly'), ('authors with adult content', 'Adult'), (f'{ONLY}, adult content', 'AdultOnly')):
        v = get(adult, k)
        told(x + tag, s, v)
        put(f'{x}{tag}Authors{s}', get(v, 'authors'), fint)


def side(x, c, s, A):
    """Everything about one experiment (x) against one group of controls (c); s is the suffix of the macros."""
    weeks, checks = get(A['weeks'], c), A['checks']
    common(x, s, get(A['main'], c), get(A['net'], f'{CORR[c]}|main'), get(A['routes'], c), get(A['net'], f'{CORR[c]}|by route'), get(A['follows'], c), get(A['groups'], f'adult authors|{c}'))
    for g, tag in (('all', ''), (ONLY, 'Only')):
        for t, lab in (('A', '0 to 3'), ('B', '4 to 7'), ('C', '8 to 11')):
            v = get(weeks, g, 'blocks', lab)
            pair(f'{x}{tag}Loss{t}{s}', get(v, 'observed'))
            pair(f'{x}{tag}LossExp{t}{s}', get(v, 'expected'))
    v = A['supply']
    pair(f'{x}SupObs{s}', get(v, f'held constant, cap 3|{c}', 'all', 'observed'))
    pair(f'{x}SupOther{s}', get(v, f'held constant, cap 3|{c}', 'all', 'other_routes'))
    q = get(v, f'supply of the authors, cap 3|{c}')
    put(f'{x}SupplyDrop{s}', 1 - q['value'] if q else None, pct(1))
    pair(f'{x}Supply{s}', q)
    v = get(A['predict'], c)
    pair(f'{x}PredP{s}', get(v, 'all', 'predicted'))
    pair(f'{x}PredO{s}', get(v, 'all', 'observed'))
    pair(f'{x}PredSlope{s}', get(v, 'all', 'slope'), 2, num, cir)
    for g, t in (('10 to 20 %', 'Mid'), ('20 to 40 %', 'High'), ('40 % or more', 'Top')):
        pair(f'{x}Pred{t}P{s}', get(v, g, 'predicted'))
        pair(f'{x}Pred{t}O{s}', get(v, g, 'observed'))
    v = get(A['size'], c)
    pair(f'{x}SizeExp{s}', get(v, 'expected'), 2, num, cir)
    pair(f'{x}SizeObs{s}', get(v, 'observed'), 2, num, cir)
    for k, tag in (('receiver in the Spanish/Catalan network', 'Core'), ('deactivated by the owner', 'Deact'), ('deleted', 'Deleted'), ('under 10 % of adult-content authors', 'LowAdult'),
                   ('first half (to January 2026)', 'Early'), ('second half (from February 2026)', 'Late'), ('one pair per receiver', 'OnePair')):
        v = get(A['groups'], f'{k}|{c}', 'all')
        told(x + tag, s, v)
        told(f'{x}{tag}Only', s, get(A['groups'], f'{k}|{c}', ONLY))
        put(f'{x}{tag}Pairs{s}', get(v, 'pairs'), fint)
    checks_of(x, s, c, checks)
    habit_of(x, s, get(A['habit'], f'T-{c}'))
    V = A['volume']
    volume_of(x, s, get(V, f'T-{c}'), get(V, f'T-{c}|six'), get(V, 'L-B'), sized(get(V, 'pairs')))


def sized(*parts):
    """Treated pairs in each group by volume, and in all."""
    if not all(parts):
        return None
    out = {k: sum(p[k] for p in parts) for k in parts[0]}
    return out | {'all': sum(out[k] for k, t in SIZES[:3])}


def experiment(x):
    A = {k: load(R / f'{NAME[x]}_{k}.json') for k in ('main', 'weeks', 'checks', 'net', 'groups', 'routes', 'predict', 'size', 'supply', 'follows', 'activity', 'volume', 'periods', 'habit')}
    A['checks'] = (A['checks'] or {}) | (A['periods'] or {})
    for c, s in (('A', ''), ('L', 'L')):
        side(x, c, s, A)
    placebos_of(x, A['checks'], get(A['routes'], 'placebo'), get(A['volume'], 'L-B'))
    v = get(A['activity'], 'everything', 'other_routes')
    pair(f'{x}TotalOther', v)
    v = get(A['activity'], 'everything', 'observed')
    pair(f'{x}Total', v)
    pair(f'{x}TotalExp', get(A['activity'], 'everything', 'expected'))
    v = get(A['activity'], 'unrelated')
    pair(f'{x}Unrel', v)
    w = get(A['groups'], 'who')
    put(f'{x}AdultMean', get(w, 'mean_share_of_adult_authors'), pct(0))
    put(f'{x}AdultRelay', get(w, 'relays_adult'), pct(0))
    put(f'{x}RecvMedian', get(w, 'receiver_reposts_per_week', 1), fint)
    put(f'{x}CoreShare', get(w, 'pairs_with_receiver_in_the_network'), pct(0))
    z = A['size']
    put(f'{x}RelayShare', get(z, 'share_of_the_flow_before'), pct(1))
    put(f'{x}RelayWeek', get(z, 'mean_relay_flow_a_week_before'), num(1))
    put(f'{x}NothingBefore', get(z, 'pairs_with_nothing_through_the_relay_before'), pct(0))
    put(f'{x}RelayWeekMedian', get(z, 'relay_flow_a_week_before', 2), num(2))
    for k, t in (('any_author', 'EveryWeek'), ('authors_of_the_panel', 'PanelWeek')):
        put(f'{x}{t}', get(z, 'through_the_relay_a_week_after_in_controls', k), num(1))
    put(f'{x}PanelShare', get(z, 'through_the_relay_a_week_after_in_controls', 'share_of_the_panel'), pct(0))
    put(f'{x}TopOne', get(z, 'flow_of_the_top_1_percent_of_pairs'), pct(0))
    put(f'{x}Followed', get(A['follows'], 'already_followed', ONLY), pct(1))
    put(f'{x}FollowedOther', get(A['follows'], 'already_followed', 'other authors'), pct(1))
    put(f'{x}SupplyKnown', get(A['supply'], 'known', 'T'), pct(0))
    # open routes, post by post
    RE = get(load(R / 'redundancy.json'), NAME[x])
    for kind, k in (('T', 'Gone'), ('A', 'Stay')):
        for lab, tag in (('authors of the panel', ''), ('receivers with 80 % of their follows downloaded', 'Wide'), (ONLY, 'Only'), ('all reposts through the relay', 'Every')):
            b = get(RE, f'{kind}|{lab}')
            for q, t in (('direct', 'Direct'), ('other', 'OtherAcc'), ('any_route', 'Any'), ('any_24h', 'Day'), ('follows_relay', 'FolRelay')):
                pair(f'{x}Red{k}{tag}{t}', get(b, q), 0)
            put(f'{x}Red{k}{tag}N', get(b, 'n'), fint)
        b = get(RE, f'{kind}|{ONLY}, each author once')
        for q, t in (('any_route', 'Any'), ('any_24h', 'Day')):
            pair(f'{x}Red{k}OnlyAuthors{t}', get(b, q), 0)
    for q, t in (('any_route', ''), ('any_24h', 'Day')):                       # level of the other routes had every repost with an open route been made anyway
        r, l0 = get(RE, 'T|authors of the panel', q, 'value'), get(A['main'], 'A', 'by_class', 'all', 'expected', 'value')
        put(f'{x}IfUsed{t}', 1 + r * l0 / (1 - l0) if r and l0 else None, pct(1))
    # shared substitutes
    con = get(load(R / 'successors.json'), NAME[x])
    two, three, near = 'two or more receivers adopt the same new account', 'three or more', '_created_near'
    for key, tag in ((two, 'Two'), (three, 'Three')):
        for part, t in (('all', ''), ('all' + near, 'Near')) + tuple((f'third {i}{n}', f'Third{w}{m}') for i, w in ((1, 'A'), (2, 'B'), (3, 'C')) for n, m in (('', ''), (near, 'Near'))):
            v = get(con, key, part)
            put(f'{x}Succ{tag}{t}', get(v, 'share_gone'), pct(1))
            put(f'{x}Succ{tag}{t}C', get(v, 'share_placebo'), pct(1))
            put(f'{x}Succ{tag}{t}Diff', get(v, 'diff'), pts(1))
            put(f'{x}Succ{tag}{t}DiffCI', get(v, 'diff_ci'), ci(1, ''))
    put(f'{x}SuccN', get(con, two, 'all', 'relays_gone'), fint)
    v = get(con, 'first_use_of_shared')
    for i, t in ((4, 'Wk'), (3, 'WkBefore')):
        put(f'{x}{t}', get(v, 'gone', i), num(1))
        put(f'{x}{t}CI', [get(v, 'gone_ci', 0, i), get(v, 'gone_ci', 1, i)] if v else None, cir(1))
        put(f'{x}{t}C', get(v, 'placebo', i), num(1))
    a, b = get(con, two, 'all' + near, 'diff'), get(con, two, 'all', 'diff')
    put(f'{x}NearOfDiff', a / b if a and b else None, pct(0))
    put(f'{x}WkShare', get(v, 'gone', 4) / sum(get(v, 'gone')) if v else None, pct(0))
    # authors' side
    s = load(R / f'authors_{NAME[x]}.json')
    for c, t in (('A', ''), ('L', 'L')):
        v = get(s, f'equal|all|{c}|win3')
        pair(f'S{x}Exp{t}', get(v, 'expected'))
        pair(f'S{x}Obs{t}', get(v, 'observed'))
        pair(f'S{x}Raw{t}', get(v, 'observed_without_supply'))
        put(f'S{x}Posting{t}', 1 - get(v, 'supply', 'value') if v else None, pct(0))
        put(f'S{x}Largest{t}', get(v, 'pairs_of_the_largest_relay'), fint)
        for k in ('pairs', 'relays'):
            put(f'S{x}{k.capitalize()}{t}', get(v, k), fint)
        v = get(s, f'weighted|{c}')
        pair(f'S{x}WExp{t}', get(v, 'expected'), 0)
        pair(f'S{x}WObs{t}', get(v, 'observed'), 0)
    return A


est = lambda v, n=1: '' if v is None else minus(f"{100 * v['value']:.{n}f}")
civ = lambda v, n=1: '' if v is None else '{(' + minus(f"{100 * v['ci'][0]:.{n}f}") + ', ' + minus(f"{100 * v['ci'][1]:.{n}f}") + ')}'
cell = lambda v, n=1: '--' if v is None else est(v, n) + ' ' + civ(v, n)
head = lambda t, n: f'\\multicolumn{{{n}}}{{@{{}}l}}{{\\textit{{{t}}}}}\\\\'


def two_lines(labels, vals):
    """Estimate on one line and its interval below, so that wide tables fit the narrow column of the journal's template."""
    return ' & '.join(labels) + ' & ' + ' & '.join(est(v, n) for v, n in vals) + '\\\\\n' + ' & ' * len(labels) + ' & '.join(civ(v, n) for v, n in vals) + '\\\\[2pt]'


def rerouting(v, o):
    """All the authors, then those who came only through the relay."""
    return [(v['expected'], 1), (v['observed'], 1), (v['rerouted'], 0), (o['expected'], 1), (o['observed'], 1), (o['rerouted'], 0), (o['authors_rerouted'], 0)]


def groups_table(main, adult, three, checks):
    """How much comes back, group by group: one line each. Flow: of what the relay would have carried, for all the authors."""
    def row(lab, v, flow, authors=True):
        return f"{lab} & {'--' if flow is None else pts(0)(flow)} & {est(v['expected'])} & {cell(v['observed'])} & {cell(v['rerouted'], 0)} & {cell(v['authors_rerouted'], 0) if authors else '--'}\\\\"
    c, sh = main['by_class'], main['by_share']
    only = c[ONLY]['share_of_relay_flow']
    rows = [row('All the authors', c['all'], 1.0)]
    for g, lab in zip(SHARES[2:], ('50\\,\\% or more', '25 to 50\\,\\%', '10 to 25\\,\\%', 'under 10\\,\\%')):
        rows.append(row(f"\\quad relay's share {lab}", sh[g], sh[g]['share_of_relay_flow'], False))
    rows.append(row('\\quad only through the relay', c[ONLY], only))
    rows += ['\\addlinespace[2pt]', head('Of those who came only through the relay', 6)]
    rows += [row('\\quad once', sh[SHARES[0]], sh[SHARES[0]]['share_of_relay_flow']), row('\\quad twice or more', sh[SHARES[1]], sh[SHARES[1]]['share_of_relay_flow'])]
    for g, lab in (('no adult content', 'without adult content'), ('adult content', 'with adult content')):
        v = adult[f'{ONLY}, {g}']
        rows.append(row(f'\\quad {lab}', v, v['share_of_relay_flow']))
    for k, lab in (('under 40 reposts', 'pairs under 40 reposts'), ('40 to 149', 'pairs with 40 to 149'), ('150 or more', 'pairs with 150 or more')):
        v = three[ONLY][k]
        rows.append(row(f'\\quad {lab}', v, v['share_of_relay_flow'] * only))
    rows += ['\\addlinespace[2pt]', head('Each pair the same', 6)]
    v = checks['each pair the same, bursts cut|T-A']
    rows += [row('\\quad all the authors', v['all'], None), row('\\quad only through the relay', v[ONLY], None)]
    return rows


def tables(A, TO):
    out = {}
    # main result
    rows = []
    for x in 'XTC':
        main = A[x]['main'] if x in A else TO
        if not main:
            continue
        b = main['A']['by_class']['all']
        rows += (['\\midrule'] if rows else []) + [head(f"{LABEL.get(x, 'Both together')} ({fint(b['pairs'])} pairs, {fint(b['relays'])} relays)", 8)]
        for c, cl in (('A', 'Same receiver'), ('L', 'Later')):
            rows.append(two_lines([cl], rerouting(main[c]['by_class']['all'], main[c]['by_class'][ONLY])))
        if x == 'C':
            for c, cl in (('A', 'Same rec., corrected'), ('L', 'Later, corrected')):
                rows.append(two_lines([cl], rerouting(TO[f'{CORR[c]}|main']['all'], TO[f'{CORR[c]}|main'][ONLY])))
    out['TableMain'] = rows
    # how much comes back, by groups
    out['TableGroups'] = groups_table(TO['A'], TO['adult authors|A'], TO['volume|T-A'], TO['checks']) if TO else []
    rows = []
    for x in 'XT':
        rows += (['\\midrule'] if rows else []) + [head(LABEL[x], 6), '\\addlinespace[2pt]'] + groups_table(A[x]['main']['A'], A[x]['groups']['adult authors|A'], A[x]['volume']['T-A'], A[x]['checks'])
    out['TableGroupsEach'] = rows
    # placebos
    rows = []
    for x in 'XTC':
        CH = A[x]['checks'] if x in A else get(TO, 'checks')
        rows += (['\\midrule'] if rows else []) + [head(LABEL.get(x, 'Both together'), 6)]
        for key, lab in (('placebo, twelve weeks|L-B', 'Twelve weeks'), ('placebo, four weeks before|T-A', 'Baseline, same receiver'), ('placebo, four weeks before|T-L', 'Baseline, later'),
                         ('spillover|A-B', 'Relays that stay')):
            v, o = get(CH, key, 'all'), get(CH, key, ONLY)
            if v:
                rows.append(f"{lab} & {cell(v['relay_left'], 0)} & {cell(v['other_routes'], 0)} & {cell(v['observed'])} & {cell(o['rerouted'], 0)} & {cell(o['authors_rerouted'], 0)}\\\\")
    out['TablePlacebo'] = rows
    # specifications
    rows = []
    for x in 'XTC':
        rows += (['\\midrule'] if rows else []) + [head(LABEL.get(x, 'Both together'), 5)]
        ch, net, sup = (A[x]['checks'], A[x]['net'], A[x]['supply']) if x in A else (get(TO, 'checks'), TO, {'held constant, cap 3|A': get(TO, 'supply|held constant, cap 3|A')})
        mn = A[x]['main'] if x in A else TO
        for blk, lab in ((get(mn, 'A', 'by_class'), 'Main'), (get(net, 'T-A corrected by L-B|main'), 'Corrected by the placebo'), (get(ch, 'finer steps|T-A'), 'Finer steps'),
                         (get(ch, 'without the limit on the scale|T-A'), 'Without the limits of $g$'), (get(ch, 'also by week of the last repost|T-A'), 'Also by week of last repost'),
                         (get(ch, 'also by quarter|T-A'), 'Also by quarter of the date'), (get(ch, 'also by whole or short window|T-A'), 'Also by whole or short window'),
                         (get(ch, 'matched on the definition window only|T-A'), 'By the definition window only'), (get(ch, 'unmatched, in units of the four weeks before|T-A'), 'No cells, in units of the baseline'),
                         (get(ch, 'unmatched, in units of the 26 weeks before|T-A'), 'No cells, in units of the 26 weeks'), (get(ch, 'each pair the same|T-A'), 'Each pair the same'), (get(ch, 'each pair the same, bursts cut|T-A'), 'Each pair the same, bursts cut'),
                         (get(sup, 'held constant, cap 3|A'), "Authors' posting held constant"), (get(ch, 'controls still there at the crawl|T-A'), 'Controls that reach the crawl'), (get(ch, 'intervals over receivers|T-A') if x in A else get(TO, 'receivers drawn once|A'), 'Intervals over receivers')):
            if blk:
                rows.append(f"{lab} & {cell(blk['all']['expected'])} & {cell(blk['all']['observed'])} & {cell(blk[ONLY]['rerouted'], 0)} & {cell(blk[ONLY]['authors_rerouted'], 0)}\\\\")
    out['TableSpecs'] = rows
    # subsets
    rows = []
    variants = [('all pairs', 'All pairs'), ('one pair per receiver', 'One pair per receiver'), ('receiver reposts under 500 a week', 'Receiver under 500 reposts a week'),
                ('receiver reposts under 100 a week', 'Receiver under 100 reposts a week'), ('relay with 5 or more habitual receivers', 'Relay with 5 or more habitual receivers'),
                ('relay with fewer than 5', 'Relay with fewer than 5'), ('no other vanished relay of weight', 'No other vanished relay of weight'),
                ('first half (to January 2026)', 'Dates up to January 2026'), ('second half (from February 2026)', 'Dates from February 2026'),
                ('deactivated by the owner', 'Account deactivated'), ('deleted', 'Account deleted'),
                ('receiver in the Spanish/Catalan network', 'Receiver in the Spanish/Catalan network'), ('receiver without adult content', 'Receiver without adult content'),
                ('under 10 % of adult-content authors', 'Under 10\\,\\% of adult-content authors'), ('10 to 50 %', '10 to 50\\,\\%'), ('50 % or more', '50\\,\\% or more')]
    for x in 'XT':
        rows += (['\\midrule'] if rows else []) + [head(LABEL[x], 4)]
        for key, lab in variants:
            b = get(A[x]['main'], 'A', 'by_class', 'all') if key == 'all pairs' else get(A[x]['groups'], f'{key}|A', 'all')
            if b and not (x == 'T' and key in ('deactivated by the owner', 'deleted')):
                rows.append(f"{lab} & {fint(b['pairs'])} & {cell(b['expected'])} & {cell(b['observed'])}\\\\")
    out['TableRobust'] = rows
    # prediction
    rows = []
    for x in 'XT':
        v = get(A[x]['predict'], 'A')
        rows += (['\\midrule'] if rows else []) + [head(LABEL[x], 5)]
        for g in (get(A[x]['predict'], 'groups') or []) + ['all'] if v else []:
            b = v[g]
            rows.append(('All pairs' if g == 'all' else g.replace(' %', '\\,\\%').capitalize()) + f" & {fint(b['pairs'])} & {cell(b['predicted'])} & {cell(b['expected'])} & {cell(b['observed'])}\\\\")
    out['TablePredict'] = rows
    # simulated draws
    rows = []
    for sc, lab in (('even', 'Equal rates'), ('uneven', 'Unequal rates'), ('surge', 'Passing surge of 25\\,\\%')):
        b = load(R / f'monte_carlo_{sc}.json')
        for i, k in enumerate(('0', '0.25', '0.5')):
            if b:
                a, o = b['cases'][k]['all'], b['cases'][k][ONLY]
                rows.append(f"{lab if i == 0 else ''} & {float(k):.2f} & {minus(f'{a['mean']:.3f}')} & {100 * a['covered']:.0f} & {minus(f'{o['mean']:.3f}')} & {100 * o['covered']:.0f}\\\\")
    out['TableSim'] = rows
    # authors' side
    rows = []
    for x in 'XT':
        s = load(R / f'authors_{NAME[x]}.json')
        rows += (['\\midrule'] if rows else []) + [head(LABEL[x], 6)]
        for g, lab in (('all', 'All'), ('under 5 %', 'Under 5\\,\\%'), ('5 to 15 %', '5 to 15\\,\\%'), ('15 to 40 %', '15 to 40\\,\\%')):
            for c, cl in (('A', 'stays'), ('L', 'later')):
                b = get(s, f'equal|{g}|{c}|win3')
                if b:
                    rows.append(f"{lab if c == 'A' else ''} & {cl} & {fint(b['pairs'])} & {fint(b['relays'])} & {cell(b['expected'])} & {cell(b['observed'])}\\\\")
    out['TableAuthors'] = rows
    return out


def main():
    data_numbers()
    A = {x: experiment(x) for x in 'XT'}
    TO = load(R / 'together.json')
    TO['checks'] |= TO['periods']
    for c, s in (('A', ''), ('L', 'L')):
        common('C', s, get(TO, c), get(TO, f'{CORR[c]}|main'), get(TO, f'routes|{c}'), get(TO, f'{CORR[c]}|by route'), get(TO, f'follows|{c}'), get(TO, f'adult authors|{c}'))
        checks_of('C', s, c, get(TO, 'checks'))
        habit_of('C', s, get(TO, f'habit|T-{c}'))
        for k, t in SIZES[:3]:
            for r, u in ROUTE[:3]:
                pair(f'C{t}Only{u}{s}', get(TO, f'volume|T-{c}|routes', k, ONLY, r, 'excess_over_relay_flow'), 0)
        volume_of('C', s, get(TO, f'volume|T-{c}'), get(TO, f'volume|T-{c}|six'), get(TO, 'volume|L-B'), sized(*(get(A[x]['volume'], 'pairs') for x in 'XT')))
        pair(f'CSupObs{s}', get(TO, f'supply|held constant, cap 3|{c}', 'all', 'observed'))
        pair(f'CSupOther{s}', get(TO, f'supply|held constant, cap 3|{c}', 'all', 'other_routes'))
        told('CRecv', s, get(TO, f'receivers drawn once|{c}', 'all'))
        told('CRecvOnly', s, get(TO, f'receivers drawn once|{c}', ONLY))
    placebos_of('C', get(TO, 'checks'), get(TO, 'routes|placebo'), get(TO, 'volume|L-B'))
    v = get(TO, 'open|sampled|T-A')
    told('COpen', '', get(v, f'{ONLY}, a route open'))
    told('CClosed', '', get(v, f'{ONLY}, no route open'))
    pair('COpenDiff', get(v, f'difference, {ONLY}', 'rerouted'), 0, pts, lambda n: ci(n, ''))
    by = [get(load(R / f'{NAME[x]}_open.json'), 'sampled_reposts_by_volume') for x in 'XT']
    for k, t in SIZES[:3]:
        put(f'Open{t}', sum(b[k]['open'] for b in by) / sum(b[k]['reposts'] for b in by) if all(by) else None, pct(0))
    put('OpenLasting', min(get(load(R / f'{NAME[x]}_open.json'), 'lasting', ONLY) or 9 for x in 'XT'), pct(0))
    put('OpenLastingX', get(load(R / 'departures_open.json'), 'lasting', ONLY), pct(0))
    r = get(TO, 'receivers')
    put('BothReceivers', get(r, 'in_both'), fint)
    put('TopOne', max(get(A[x]['size'], 'flow_of_the_top_1_percent_of_pairs') or 0 for x in 'XT') or None, pct(0))
    put('SupplyCoverage', min((get(A[x]['supply'], 'known', 'T') or 9) for x in 'XT'), pct(0))
    RE = load(R / 'redundancy.json')
    ns = [get(RE, NAME[x], 'T|authors of the panel', 'n') for x in 'XT']
    put('RedN', sum(ns) if all(ns) else None, fint)
    SU = load(R / 'successors.json')
    rn = [get(SU, NAME[x], 'two or more receivers adopt the same new account', 'all_created_near') for x in 'XT']
    put('SuccChanceNear', min(v['share_gone'] / v['share_placebo'] for v in rn) if all(rn) and all(v['share_placebo'] for v in rn) else None, lambda v: WORDS.get(int(v), str(int(v))))
    # the test on simulated data: how many of the quantities have the truth inside their interval, and the parts where nothing should differ
    SI = {x: load(R / f'simulated_{NAME[x]}.json') for x in 'XT'}
    known = [v for b in SI.values() for k, g in (b or {}).items() if k in (f'T-{c}|{a}' for c in 'AL' for a in ('all', ONLY)) for v in g.values()]
    put('SimAll', len(known) or None, fint)
    put('SimIn', sum(v['inside'] for v in known) if known else None, fint)
    put('SimOff', max(max(v['ci'][0] - v['truth'], v['truth'] - v['ci'][1], 0.0) for v in known) if known else None, pts(1))
    byq = [v for b in SI.values() for k, g in (b or {}).items() if k in (f'T-{c} by quarter|{a}' for c in 'AL' for a in ('all', ONLY)) for v in g.values()]
    put('SimQuarterIn', sum(v['inside'] for v in byq) if byq else None, fint)
    put('SimQuarterOff', max(max(v['ci'][0] - v['truth'], v['truth'] - v['ci'][1], 0.0) for v in byq) if byq else None, pts(1))
    for x in 'XT':
        for k, t in (*SIZES[:3], ('each pair the same', 'Pair')):
            put(f'{x}Sim{t}', get(SI[x], f'T-A|{ONLY}, by pairs', k, 'estimate'), pct(0))
    steps = lambda c: ', '.join(str(v) if b == v + 1 else f'{v}--{b - 1}' for v, b in zip(c, c[1:])) + f' and {c[-1]} or more'
    for k, v in STEPS.items():
        put('STEPS' + k.replace('_', '').upper(), v, steps)
    lines = ['% generated by code/paper3_numbers.py: do not edit'] + [f"\\newcommand{{\\{k}}}{{{v['tex']}}}" for k, v in M.items()]
    T = tables(A, TO)
    lines += [f'\\newcommand{{\\{k}}}{{%\n' + '\n'.join(v) + '}' for k, v in T.items()]
    OUT.mkdir(exist_ok=True)
    (OUT / 'numbers.tex').write_text('\n'.join(lines) + '\n')
    (OUT / 'numbers.json').write_text(json.dumps(M, indent=1))
    missing, used = [k for k, v in M.items() if '??' in v['tex']], set()
    for f in list((OUT / 'sections').glob('*.tex')) + [OUT / 'manuscript.tex']:
        if f.exists():
            used |= set(re.findall(r'\\([A-Z][A-Za-z]+)', f.read_text()))
    print(f'{len(M)} macros; missing values: {len(missing)}; missing and used in the text: {sorted(set(missing) & used)}')
    print('used in the text and not defined here:', sorted(u for u in used if u not in M and u not in T and u not in ('RequirePackage', 'Alph')))


if __name__ == '__main__':
    main()
