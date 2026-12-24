"""Event panel for «removing a relay». Reads the working tables of removal_extract.py, removal_extract_exits.py and removal_slim.py.

Unit: an event = (receiver v, relay p, date T). The receiver reposted through the relay at least MIN_DEF times in the
definition window [T - 26 weeks, T - 4 weeks). Four kinds of event:

  T  treated: the relay disappeared at T (first !takedown label, or last recorded transmission of an account that left).
  L  later:   the relay disappears at least 16 weeks after T; T is a placebo date (the 15th of a month).
  A  alive:   another relay of the receiver of a T event, at the same date.
  B  alive:   another relay of the receiver of an L event, at the same date (L against B is the full placebo).

Controls A and B are up to K_A relays per event, the ones whose count in the definition window is closest, among those that were
still there twelve weeks after the date: alive when the crawl saw them, or gone later but with a transmission after T + 12 weeks.
Nothing is asked about what happened to them after that.

Departures (REMOVAL_LATE=10). An account that left has no public date, so T is its last recorded transmission and only relays that
were busy until the end can be used. Two corrections, or the treated baseline would be inflated by construction:
  - the last transmission of each relay is taken out of the data (given an event at T, the rest of the process is unchanged);
  - being busy (REMOVAL_LATE or more transmissions in the 28 days before the date) is asked of the reposts made by OTHER
    receivers, so that no pair is selected on its own baseline, and it is asked of the four kinds of event alike.

Sources of an event: the authors whose posts the receiver reposted through the relay in the definition window.
Kept sources: alive when the crawl saw them, not the receiver, not the relay, and not received before T through any
other account that later disappeared (so that one event measures one removal, and control sets are not contaminated).

Outputs in REMOVAL_PANEL (hashed ids only):
  events.parquet   one row per event, with counts and flags
  ea.parquet       one row per event and kept source (sid): reposts in the definition, pre (4 weeks) and post (12 weeks)
                   windows, by route (f through the relay, d with no `via`, o through another account)
  eaw.parquet      the same by week (sid, w): f, d, k (another account that the receiver already used four weeks before T), n (one
                   it had never used until then)
  tot.parquet      weekly totals of the receiver per event (all reposts, reposts with via)
  vf.parquet       weekly reposts through the relay per event (any author)

  REMOVAL_WORK    directory with tv, td, acct    REMOVAL_RR    reposts of the receivers (one or more files, comma-separated)
  REMOVAL_PANEL   output directory               REMOVAL_SLIM  every repost of the crawl (use of the control relays by anyone)
"""
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
WORK = Path(os.environ.get('REMOVAL_WORK', 'work'))
PANEL = Path(os.environ.get('REMOVAL_PANEL', WORK / 'takedowns'))
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))
SLIM = os.environ.get('REMOVAL_SLIM', str(WORK / 'slim/reposts_slim.parquet'))
W = 7 * 86400 * 1_000_000            # one week in microseconds
DAY = 86400 * 1_000_000
D0, D1, POST = 26, 4, 12             # definition window [T - D0 w, T - D1 w); pre [T - D1 w, T); post [T, T + POST w)
MIN_DEF = 10
K_A = 3                              # controls of the same receiver per event
K_NEAR = 10                          # candidates looked at, by closeness, before asking whether they were still there and busy
K_L = 2                              # placebo months per later-treated pair
GAP_L = 16                           # weeks between the placebo date and the real disappearance, at least
MONTHS = ('2025-08-15', '2026-08-15')
BIN = 6 * 3600 * 1_000_000           # bins for the receiver totals and for the use of the control relays
LATE = int(os.environ.get('REMOVAL_LATE', 0))
# The slim repost table ends on 2026-10-14 23:59 UTC (repositories were downloaded from 2026-10-18 on), so an event
# needs its twelve weeks before that date, not only before the receiver's download.
DATA_END = int(os.environ.get('REMOVAL_DATA_END_US', 1792022400000000))   # 2026-10-15 00:00 UTC in microseconds
VANISHED = "('takedown', 'deactivated', 'not_found')"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (PANEL / 'tmp').mkdir(parents=True, exist_ok=True)
    db = PANEL / 'panel.duckdb'
    if db.exists():
        db.unlink()
    con = duckdb.connect(str(db), config={'threads': int(os.environ.get('REMOVAL_THREADS', 3)),
                                          'memory_limit': os.environ.get('REMOVAL_MEM', '6GB'),
                                          'temp_directory': str(PANEL / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    res = {'design': dict(def_weeks=[-D0, -D1], pre_weeks=[-D1, 0], post_weeks=[0, POST], min_def=MIN_DEF, k_alive=K_A,
                          k_later=K_L, gap_later_weeks=GAP_L, late_by_others=LATE)}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)

    def n(table, where='TRUE'):
        return con.execute(f'SELECT count(*) FROM {table} WHERE {where}').fetchone()[0]

    con.execute(f"CREATE VIEW tv0 AS SELECT * FROM read_parquet('{WORK / 'tv.parquet'}')")
    con.execute(f"CREATE TABLE acct AS SELECT did_h, cls, fetched_us FROM read_parquet('{WORK / 'acct.parquet'}')")
    con.execute(f"CREATE TABLE td AS SELECT * FROM read_parquet('{WORK / 'td.parquet'}')")
    con.execute(f'CREATE MACRO wk(t, t_event) AS CAST(floor((t - t_event) / {float(W)}) AS INTEGER)')
    rr_files = [x for x in os.environ.get('REMOVAL_RR', str(WORK / 'rr.parquet')).split(',') if x]
    if LATE:                                                          # the last transmission of each relay that left, out of every count
        con.execute('CREATE TABLE last AS SELECT x.p_h, arg_max(x.v_h, x.t) AS v_h, max(x.t) AS t FROM tv0 x JOIN td USING (p_h) GROUP BY 1')
        out = 'ANTI JOIN last l ON l.v_h = x.v_h AND l.p_h = x.p_h AND l.t = x.t'
    else:
        out = ''
    con.execute(f'CREATE VIEW tv AS SELECT x.* FROM tv0 x {out}')
    con.execute(f'CREATE VIEW rr AS SELECT x.v_h, x.author_h, x.t, x.p_h FROM read_parquet({rr_files!r}) x {out}')
    con.execute("""CREATE TABLE recv AS SELECT x.v_h, max(a.fetched_us) AS fetched_us
                   FROM (SELECT DISTINCT v_h FROM tv0) x JOIN acct a ON a.did_h = x.v_h GROUP BY 1""")
    say(f'receivers with a download date: {n("recv", "fetched_us IS NOT NULL"):,} of {n("recv"):,}')

    # ---- events: treated and later
    con.execute(f"""CREATE TABLE ev_t AS
        WITH c AS (SELECT tv.v_h, tv.p_h, td.label_us AS t_ev,
                          count(*) FILTER (WHERE tv.t >= td.label_us - {D0 * W} AND tv.t < td.label_us - {D1 * W}) AS n_def,
                          count(*) FILTER (WHERE tv.t >= td.label_us - {D1 * W} AND tv.t < td.label_us) AS n_pre
                   FROM tv JOIN td USING (p_h) GROUP BY 1, 2, 3)
        SELECT row_number() OVER (ORDER BY c.v_h, c.p_h) AS eid, c.* FROM c JOIN recv r USING (v_h)
        WHERE c.n_def >= {MIN_DEF} AND r.fetched_us >= c.t_ev + {POST * W} AND c.t_ev + {POST * W} <= {DATA_END}""")
    n_t = n('ev_t')
    con.execute(f"""CREATE TABLE months AS SELECT epoch_us(m) AS t_ev
                    FROM generate_series(TIMESTAMP '{MONTHS[0]}', TIMESTAMP '{MONTHS[1]}', INTERVAL 1 MONTH) g(m)""")
    con.execute(f"""CREATE TABLE ev_l AS
        WITH c AS (SELECT tv.v_h, tv.p_h, m.t_ev,
                          count(*) FILTER (WHERE tv.t >= m.t_ev - {D0 * W} AND tv.t < m.t_ev - {D1 * W}) AS n_def,
                          count(*) FILTER (WHERE tv.t >= m.t_ev - {D1 * W} AND tv.t < m.t_ev) AS n_pre
                   FROM tv JOIN td USING (p_h) JOIN months m ON td.label_us >= m.t_ev + {GAP_L * W}
                   GROUP BY 1, 2, 3),
             k AS (SELECT c.* FROM c JOIN recv r USING (v_h) WHERE c.n_def >= {MIN_DEF} AND r.fetched_us >= c.t_ev + {POST * W}
                         AND c.t_ev + {POST * W} <= {DATA_END})
        SELECT {n_t} + row_number() OVER (ORDER BY v_h, p_h, t_ev) AS eid, * FROM
          (SELECT * FROM k QUALIFY row_number() OVER (PARTITION BY v_h, p_h ORDER BY hash(v_h, p_h, t_ev)) <= {K_L})""")
    n_l = n('ev_l')
    say(f'habitual pairs: {n_t:,} at the disappearance, {n_l:,} at placebo dates')
    con.execute("""CREATE TABLE parent AS SELECT eid, 'T' AS kind, v_h, p_h, t_ev, n_def, n_pre FROM ev_t
                   UNION ALL SELECT eid, 'L', v_h, p_h, t_ev, n_def, n_pre FROM ev_l""")
    if LATE:                                                          # transmissions through the relay by the other receivers in the 28 days before the date
        con.execute('CREATE TABLE d AS SELECT DISTINCT p_h, t_ev FROM parent')
        con.execute(f"""CREATE TABLE late AS SELECT d.p_h, d.t_ev, x.v_h, count(*) AS n FROM tv0 x JOIN d ON d.p_h = x.p_h
                        WHERE x.t >= d.t_ev - {28 * DAY} AND x.t < d.t_ev GROUP BY ALL""")
        con.execute(f"""CREATE TABLE busy AS SELECT e.eid FROM parent e
                        JOIN (SELECT p_h, t_ev, sum(n) AS n FROM late GROUP BY 1, 2) a ON a.p_h = e.p_h AND a.t_ev = e.t_ev
                        LEFT JOIN late o ON o.p_h = e.p_h AND o.t_ev = e.t_ev AND o.v_h = e.v_h WHERE a.n - coalesce(o.n, 0) >= {LATE}""")
        before = dict(con.execute('SELECT kind, count(*) FROM parent GROUP BY 1').fetchall())
        con.execute('DELETE FROM parent WHERE eid NOT IN (SELECT eid FROM busy)')
        res['relay_busy_for_others'] = {'before': before, 'kept': dict(con.execute('SELECT kind, count(*) FROM parent GROUP BY 1').fetchall())}
        say(f'relay busy for the other receivers until the date: {res["relay_busy_for_others"]}')
    for k, name in (('T', 'treated'), ('L', 'placebo')):
        res[f'{name}_events_by_month'] = dict(con.execute(f"SELECT strftime(make_timestamp(t_ev), '%Y-%m'), count(*) FROM parent WHERE kind = '{k}' GROUP BY 1 ORDER BY 1").fetchall())

    # ---- controls of the same receiver
    con.execute(f"""CREATE TABLE vp AS SELECT r.v_h, r.p_h, count(*) AS n, min(r.t) AS t_first FROM rr r JOIN (SELECT DISTINCT v_h FROM parent) x USING (v_h)
                    WHERE r.p_h IS NOT NULL GROUP BY 1, 2 HAVING count(*) >= {MIN_DEF}""")
    say(f'habitual pairs of these receivers with any relay ({MIN_DEF}+ reposts overall): {n("vp"):,}')
    con.execute('CREATE TABLE vd AS SELECT DISTINCT v_h, t_ev FROM parent')
    con.execute(f"""CREATE TABLE cand0 AS
        SELECT r.v_h, d.t_ev, r.p_h, count(*) FILTER (WHERE r.t < d.t_ev - {D1 * W}) AS n_def, count(*) FILTER (WHERE r.t >= d.t_ev - {D1 * W}) AS n_pre
        FROM rr r JOIN vp ON vp.v_h = r.v_h AND vp.p_h = r.p_h JOIN vd d ON d.v_h = r.v_h
        WHERE r.t >= d.t_ev - {D0 * W} AND r.t < d.t_ev GROUP BY ALL HAVING count(*) FILTER (WHERE r.t < d.t_ev - {D1 * W}) >= {MIN_DEF}""")
    con.execute(f"""CREATE TABLE cand AS SELECT e.eid AS teid, e.kind AS pkind, e.v_h, c.p_h, e.t_ev, c.n_def, c.n_pre,
                           row_number() OVER (PARTITION BY e.eid ORDER BY abs(ln(c.n_def::DOUBLE / e.n_def)), c.p_h) AS near
                    FROM parent e JOIN cand0 c ON c.v_h = e.v_h AND c.t_ev = e.t_ev WHERE c.p_h <> e.p_h QUALIFY near <= {K_NEAR}""")
    say(f'other relays of the same receivers, the {K_NEAR} closest per event: {n("cand"):,}')
    con.execute('CREATE TABLE cr AS SELECT DISTINCT p_h FROM cand')
    con.execute('SET threads = 1')                                     # one reader, in order: several of them make a hard disk jump between row groups
    con.execute(f"""CREATE TABLE ru AS SELECT s.via_parent_h AS p_h, CAST(floor(s.tid_us / {float(BIN)}) AS BIGINT) * {BIN} AS tb, count(*) AS n
                    FROM read_parquet('{SLIM}') s JOIN cr ON cr.p_h = s.via_parent_h GROUP BY 1, 2""")
    con.execute(f"SET threads = {int(os.environ.get('REMOVAL_THREADS', 3))}")
    say(f'use of {n("cr"):,} of those relays by anyone, in bins of six hours: {n("ru"):,}')
    con.execute(f"""CREATE TABLE cok AS
        WITH l AS (SELECT p_h, max(tb) AS t_last FROM ru GROUP BY 1),
             b AS (SELECT x.p_h, x.t_ev, sum(ru.n) AS n FROM (SELECT DISTINCT p_h, t_ev FROM cand) x JOIN ru ON ru.p_h = x.p_h
                   WHERE ru.tb >= x.t_ev - {28 * DAY} AND ru.tb < x.t_ev GROUP BY 1, 2)
        SELECT c.*, coalesce(a.cls, 'unseen') AS cls, coalesce(b.n, 0) - c.n_pre AS late_others,
               (coalesce(a.cls, 'unseen') = 'alive' OR l.t_last >= c.t_ev + {POST * W}) AS there
        FROM cand c LEFT JOIN acct a ON a.did_h = c.p_h LEFT JOIN l ON l.p_h = c.p_h LEFT JOIN b ON b.p_h = c.p_h AND b.t_ev = c.t_ev""")
    res['controls_considered'] = {f'{k}|{c}': {'n': a, 'there_12_weeks_later': int(b or 0), 'and_busy': int(d or 0)} for k, c, a, b, d in con.execute(
        f'SELECT pkind, cls, count(*), sum(there::INT), sum((there AND late_others >= {LATE})::INT) FROM cok GROUP BY 1, 2 ORDER BY 1, 3 DESC').fetchall()}
    con.execute(f"""CREATE TABLE ev_c AS SELECT {n_t + n_l} + row_number() OVER (ORDER BY teid, p_h) AS eid, * FROM
          (SELECT teid, CASE WHEN pkind = 'T' THEN 'A' ELSE 'B' END AS kind, v_h, p_h, t_ev, n_def, n_pre, cls <> 'alive' AS gone_later, late_others
           FROM cok WHERE there AND late_others >= {LATE} QUALIFY row_number() OVER (PARTITION BY teid ORDER BY near) <= {K_A})""")
    say(f'control relays considered, by state at the crawl: {res["controls_considered"]}')
    con.execute("""CREATE TABLE ev AS
        SELECT eid, kind, eid AS teid, v_h, p_h, t_ev, n_def, n_pre, TRUE AS gone_later, NULL::BIGINT AS late_others FROM parent
        UNION ALL SELECT eid, kind, teid, v_h, p_h, t_ev, n_def, n_pre, gone_later, late_others FROM ev_c""")
    res['events'] = dict(con.execute('SELECT kind, count(*) FROM ev GROUP BY 1').fetchall())
    res['controls_that_disappear_later'] = dict(con.execute("SELECT kind, count(*) FROM ev_c WHERE gone_later GROUP BY 1").fetchall())
    say(f'events: {res["events"]}; controls that disappear later: {res["controls_that_disappear_later"]}')
    for t in ('cand0', 'cand', 'cok', 'ru'):
        con.execute(f'DROP TABLE {t}')

    # ---- sources of each event, and the exclusions
    con.execute(f"""CREATE TABLE es0 AS
        SELECT e.eid, e.v_h, e.p_h, e.t_ev, r.author_h, count(*) AS f_def0
        FROM rr r JOIN ev e ON r.v_h = e.v_h AND r.p_h = e.p_h
        WHERE r.t >= e.t_ev - {D0 * W} AND r.t < e.t_ev - {D1 * W} GROUP BY ALL""")
    say(f'event-source rows before exclusions: {n("es0"):,}')
    con.execute(f"""CREATE TABLE rr_van AS SELECT r.v_h, r.author_h, r.t, r.p_h
                    FROM rr r JOIN (SELECT did_h FROM acct WHERE cls IN {VANISHED}) a ON a.did_h = r.p_h""")
    say(f'reposts of these receivers through accounts that later disappeared: {n("rr_van"):,}')
    con.execute(f"""CREATE TABLE ex AS SELECT DISTINCT s.eid, s.author_h FROM es0 s JOIN rr_van r ON r.v_h = s.v_h AND r.author_h = s.author_h
                    WHERE r.p_h <> s.p_h AND r.t >= s.t_ev - {D0 * W} AND r.t < s.t_ev""")
    con.execute("""CREATE TABLE es AS
        SELECT s.*, coalesce(a.cls, 'unseen') AS a_cls, (x.eid IS NOT NULL) AS in_ex,
               coalesce(s.author_h <> s.v_h AND s.author_h <> s.p_h AND a.cls = 'alive' AND x.eid IS NULL, FALSE) AS keep
        FROM es0 s LEFT JOIN acct a ON a.did_h = s.author_h LEFT JOIN ex x ON x.eid = s.eid AND x.author_h = s.author_h""")
    con.execute('DROP TABLE es0')
    con.execute('CREATE TABLE ks AS SELECT row_number() OVER (ORDER BY eid, author_h) - 1 AS sid, eid, v_h, p_h, t_ev, author_h FROM es WHERE keep')
    res['sources_by_state'] = dict(con.execute('SELECT a_cls, count(*) FROM es GROUP BY 1 ORDER BY 2 DESC').fetchall())
    res['sources_kept'] = n('ks')
    res['sources_shared_with_other_vanished_relay'] = n('es', 'in_ex')
    say(f'sources by state: {res["sources_by_state"]}; shared with another vanished relay: {res["sources_shared_with_other_vanished_relay"]:,}; kept: {res["sources_kept"]:,}')

    # ---- weekly flow of each source by route
    con.execute("""CREATE TABLE rk AS SELECT r.v_h, r.author_h, r.t, r.p_h FROM rr r
                   JOIN (SELECT DISTINCT v_h, author_h FROM ks) k ON k.v_h = r.v_h AND k.author_h = r.author_h""")
    say(f'reposts of those sources by these receivers: {n("rk"):,}')
    con.execute("""CREATE TABLE fu AS SELECT r.v_h, r.p_h, min(r.t) AS t0 FROM rr r
                   JOIN (SELECT DISTINCT v_h, p_h FROM rk WHERE p_h IS NOT NULL) x ON x.v_h = r.v_h AND x.p_h = r.p_h GROUP BY 1, 2""")
    say(f'first use of each of the accounts they came through: {n("fu"):,}')
    con.execute(f"""CREATE TABLE eaw AS
        SELECT s.sid, CAST(wk(r.t, s.t_ev) AS TINYINT) AS w, CAST(count(*) FILTER (WHERE r.p_h = s.p_h) AS INTEGER) AS f, CAST(count(*) FILTER (WHERE r.p_h IS NULL) AS INTEGER) AS d,
               CAST(count(*) FILTER (WHERE r.p_h <> s.p_h AND fu.t0 < s.t_ev - {D1 * W}) AS INTEGER) AS k, CAST(count(*) FILTER (WHERE r.p_h <> s.p_h AND fu.t0 >= s.t_ev - {D1 * W}) AS INTEGER) AS n
        FROM rk r JOIN ks s ON s.v_h = r.v_h AND s.author_h = r.author_h LEFT JOIN fu ON fu.v_h = r.v_h AND fu.p_h = r.p_h
        WHERE r.t >= s.t_ev - {D0 * W} AND r.t < s.t_ev + {POST * W} GROUP BY 1, 2""")
    say(f'weekly flow by source: {n("eaw"):,} rows')
    con.execute('DROP TABLE rk')
    con.execute('DROP TABLE fu')
    win = {'def': f'w < {-D1}', 'pre': f'w >= {-D1} AND w < 0', 'post': 'w >= 0'}
    cols = ', '.join(f'coalesce(sum({e}) FILTER (WHERE {c}), 0)::INTEGER AS {r}_{x}' for x, c in win.items() for r, e in (('f', 'f'), ('d', 'd'), ('o', 'k + n')))
    con.execute(f'CREATE TABLE ea AS SELECT s.sid, s.eid, s.author_h, x.* EXCLUDE (sid) FROM ks s JOIN (SELECT sid, {cols} FROM eaw GROUP BY 1) x USING (sid)')
    assert n('ea') == res['sources_kept']

    # ---- receiver totals and reposts through the relay, per week
    con.execute(f"""CREATE TABLE tot_bin AS SELECT v_h, CAST(floor(t / {float(BIN)}) AS BIGINT) * {BIN} AS tb, count(*) AS n, count(p_h) AS n_via
                    FROM rr WHERE v_h IN (SELECT DISTINCT v_h FROM parent) GROUP BY 1, 2""")
    con.execute(f"""CREATE TABLE totd AS SELECT x.v_h, x.t_ev, wk(d.tb, x.t_ev) AS w, sum(d.n)::INTEGER AS n, sum(d.n_via)::INTEGER AS n_via
                    FROM tot_bin d JOIN vd x ON d.v_h = x.v_h WHERE d.tb >= x.t_ev - {D0 * W} AND d.tb < x.t_ev + {POST * W} GROUP BY 1, 2, 3""")
    con.execute('CREATE TABLE tot AS SELECT e.eid, x.w, x.n, x.n_via FROM parent e JOIN totd x ON x.v_h = e.v_h AND x.t_ev = e.t_ev')
    con.execute(f"""CREATE TABLE vf AS SELECT e.eid, wk(r.t, e.t_ev) AS w, count(*)::INTEGER AS n
                    FROM rr r JOIN ev e ON r.v_h = e.v_h AND r.p_h = e.p_h
                    WHERE r.t >= e.t_ev - {D0 * W} AND r.t < e.t_ev + {POST * W} GROUP BY 1, 2""")
    con.execute(f"""CREATE TABLE evx AS SELECT e.eid, count(*) AS n_other_van, count(DISTINCT r.p_h) AS k_other_van
                    FROM rr_van r JOIN ev e ON r.v_h = e.v_h
                    WHERE r.p_h <> e.p_h AND r.t >= e.t_ev - {D0 * W} AND r.t < e.t_ev GROUP BY 1""")
    con.execute("""CREATE TABLE events AS
        SELECT e.*, strftime(make_timestamp(e.t_ev), '%Y-%m') AS month, vp.t_first,
               coalesce(s.n_src, 0) AS n_src, coalesce(s.n_keep, 0) AS n_keep, coalesce(s.n_ex, 0) AS n_ex,
               coalesce(x.n_other_van, 0) AS n_other_van, coalesce(x.k_other_van, 0) AS k_other_van,
               coalesce(t.n_via_before, 0) AS n_via_before, coalesce(t.n_before, 0) AS n_before
        FROM ev e LEFT JOIN vp ON vp.v_h = e.v_h AND vp.p_h = e.p_h
        LEFT JOIN (SELECT eid, count(*) AS n_src, count(*) FILTER (WHERE keep) AS n_keep, count(*) FILTER (WHERE in_ex) AS n_ex FROM es GROUP BY 1) s USING (eid)
        LEFT JOIN evx x USING (eid)
        LEFT JOIN (SELECT v_h, t_ev, sum(n_via) FILTER (WHERE w < 0) AS n_via_before, sum(n) FILTER (WHERE w < 0) AS n_before FROM totd GROUP BY 1, 2) t
               ON t.v_h = e.v_h AND t.t_ev = e.t_ev""")
    for name, order in (('events', 'eid'), ('ea', 'sid'), ('eaw', 'sid, w'), ('tot', 'eid, w'), ('vf', 'eid, w')):
        con.execute(f"COPY (SELECT * FROM {name} ORDER BY {order}) TO '{PANEL / (name + '.parquet')}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    res['rows'] = {name: n(name) for name in ('events', 'ea', 'eaw', 'tot', 'vf')}
    res['events_with_kept_sources'] = dict(con.execute('SELECT kind, count(*) FROM events WHERE n_keep > 0 GROUP BY 1').fetchall())
    (OUT / f'panel_{PANEL.name}.json').write_text(json.dumps(res, indent=1))
    say(f'done: {res["rows"]}')
    con.close()
    db.unlink()


if __name__ == '__main__':
    main()
