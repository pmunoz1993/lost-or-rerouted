"""Source side of «removing a relay»: weekly reach of the authors that depended on a relay, around its removal.

Reads only the working tables of removal_src_extract.py: sr (every repost, by the downloaded accounts, of
the posts of the selected authors), src_pairs, td, acct.

Unit: an event = (source a, relay p, date T). In the definition window [T - 26 weeks, T - 4 weeks) at least MIN_AR
reposts of the source's posts were made through the relay, and they were at least MIN_SHARE of all the reposts of
the source's posts. Kinds:
  T  the relay was taken down at T (date of its first !takedown label)
  L  the relay is taken down at least 16 weeks after T; T is a placebo date (the 15th of a month)
  A  the relay was alive when the crawl saw it; T is a placebo date (sources from a 1-in-16 sample of authors)
The relay's own reposts are left out everywhere (those of a taken-down relay are not in the data).

Outputs in the working directory: src_events.parquet (one row per event), src_pan.parquet (weekly counts per event
and route: 0 no via, 1 through the relay, 2 through another account; and distinct reposters per week).
"""
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
WORK = Path(os.environ.get('REMOVAL_WORK', 'work'))
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))
W = 7 * 86400 * 1_000_000
D0, D1, POST = 26, 4, 12
MIN_AR = 10
MIN_SHARE = 0.05
K_PL = 2                              # placebo months per pair (kinds L and A)
GAP_L = 16
MONTHS = ('2025-08-15', '2026-08-15')
DATA_END = int(os.environ.get('REMOVAL_DATA_END_US', 1792022400000000))   # 2026-10-15 00:00 UTC
VANISHED = "('takedown', 'deactivated', 'not_found')"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (WORK / 'tmp').mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 3)), 'memory_limit': os.environ.get('REMOVAL_MEM', '6GB'),
                                 'temp_directory': str(WORK / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    res = {'design': dict(def_weeks=[-D0, -D1], pre_weeks=[-D1, 0], post_weeks=[0, POST], min_reposts_through_relay=MIN_AR,
                          min_share=MIN_SHARE, placebo_months_per_pair=K_PL, gap_later_weeks=GAP_L)}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)

    def n(table, where='TRUE'):
        return con.execute(f'SELECT count(*) FROM {table} WHERE {where}').fetchone()[0]

    con.execute(f"CREATE TABLE sr AS SELECT v_h, author_h, t, p_h FROM read_parquet('{WORK / 'sr.parquet'}')")
    con.execute(f"CREATE TABLE pairs AS SELECT * FROM read_parquet('{WORK / 'src_pairs.parquet'}')")
    con.execute(f"CREATE TABLE td AS SELECT p_h, label_us FROM read_parquet('{WORK / 'td.parquet'}')")
    con.execute(f"CREATE TABLE van AS SELECT did_h FROM read_parquet('{WORK / 'acct.parquet'}') WHERE cls IN {VANISHED}")
    con.execute(f'CREATE MACRO wk(t, t_event) AS CAST(floor((t - t_event) / {float(W)}) AS INTEGER)')
    con.execute(f"""CREATE TABLE months AS SELECT epoch_us(m) AS t_ev
                    FROM generate_series(TIMESTAMP '{MONTHS[0]}', TIMESTAMP '{MONTHS[1]}', INTERVAL 1 MONTH) g(m)""")
    say(f'reposts loaded: {n("sr"):,}; pairs: {dict(con.execute("SELECT kind, count(*) FROM pairs GROUP BY 1").fetchall())}')

    # candidate events: a pair and a date
    con.execute(f"""CREATE TABLE cand AS
        SELECT 'T' AS kind, p.author_h, p.p_h, td.label_us AS t_ev FROM pairs p JOIN td USING (p_h) WHERE p.kind = 'td'
        UNION ALL
        SELECT 'L', p.author_h, p.p_h, m.t_ev FROM pairs p JOIN td USING (p_h) JOIN months m ON td.label_us >= m.t_ev + {GAP_L * W} WHERE p.kind = 'td'
        UNION ALL
        SELECT 'A', p.author_h, p.p_h, m.t_ev FROM pairs p, months m WHERE p.kind = 'alive'""")
    con.execute(f'DELETE FROM cand WHERE t_ev + {POST * W} > {DATA_END}')
    say(f'candidate events: {dict(con.execute("SELECT kind, count(*) FROM cand GROUP BY 1").fetchall())}')
    # window counts of each candidate (the relay's own reposts are left out)
    con.execute(f"""CREATE TABLE cw AS
        SELECT c.kind, c.author_h, c.p_h, c.t_ev,
               count(*) FILTER (WHERE s.t < c.t_ev - {D1 * W}) AS n_def,
               count(*) FILTER (WHERE s.t < c.t_ev - {D1 * W} AND s.p_h = c.p_h) AS ar_def,
               count(*) FILTER (WHERE s.t >= c.t_ev - {D1 * W} AND s.t < c.t_ev) AS n_pre,
               count(*) FILTER (WHERE s.t >= c.t_ev - {D1 * W} AND s.t < c.t_ev AND s.p_h = c.p_h) AS ar_pre,
               count(*) FILTER (WHERE s.t < c.t_ev AND s.p_h IS NOT NULL) AS via_before,
               count(*) FILTER (WHERE s.t < c.t_ev AND s.p_h <> c.p_h AND v.did_h IS NOT NULL) AS other_van_before,
               count(DISTINCT s.v_h) FILTER (WHERE s.t < c.t_ev - {D1 * W}) AS reposters_def
        FROM cand c JOIN sr s ON s.author_h = c.author_h LEFT JOIN van v ON v.did_h = s.p_h
        WHERE s.t >= c.t_ev - {D0 * W} AND s.t < c.t_ev AND s.v_h <> c.p_h
        GROUP BY 1, 2, 3, 4""")
    con.execute(f"""CREATE TABLE ev AS
        SELECT row_number() OVER (ORDER BY kind, author_h, p_h, t_ev) AS eid, *, ar_def / n_def AS share,
               strftime(make_timestamp(t_ev), '%Y-%m') AS month
        FROM (SELECT * FROM cw WHERE ar_def >= {MIN_AR} AND ar_def >= {MIN_SHARE} * n_def
              QUALIFY kind = 'T' OR row_number() OVER (PARTITION BY kind, author_h, p_h ORDER BY hash(author_h, p_h, t_ev)) <= {K_PL})""")
    res['events'] = dict(con.execute('SELECT kind, count(*) FROM ev GROUP BY 1').fetchall())
    res['events_active'] = dict(con.execute('SELECT kind, count(*) FROM ev WHERE ar_pre >= 1 GROUP BY 1').fetchall())
    res['relays'] = dict(con.execute('SELECT kind, count(DISTINCT p_h) FROM ev GROUP BY 1').fetchall())
    res['sources'] = dict(con.execute('SELECT kind, count(DISTINCT author_h) FROM ev GROUP BY 1').fetchall())
    for k in 'TLA':
        r = con.execute(f"SELECT quantile_cont(share, [0.25, 0.5, 0.75, 0.95]), quantile_cont(n_def, [0.25, 0.5, 0.75, 0.95]) FROM ev WHERE kind = '{k}'").fetchone()
        res[f'share_quartiles_{k}'] = [round(float(x), 4) for x in (r[0] or [])]
        res[f'reposts_in_definition_window_quartiles_{k}'] = [float(x) for x in (r[1] or [])]
    say(f'events: {res["events"]}; with the relay still in use in the last four weeks: {res["events_active"]}; relays {res["relays"]}; sources {res["sources"]}')
    say(f"share of the source's reposts that came through the relay (p25, p50, p75, p95): T {res['share_quartiles_T']} "
        f"L {res['share_quartiles_L']} A {res['share_quartiles_A']}")
    res['treated_events_by_month'] = dict(con.execute("SELECT month, count(*) FROM ev WHERE kind = 'T' GROUP BY 1 ORDER BY 1").fetchall())

    con.execute(f"""CREATE TABLE pan AS
        SELECT e.eid, wk(s.t, e.t_ev) AS w, CASE WHEN s.p_h IS NULL THEN 0 WHEN s.p_h = e.p_h THEN 1 ELSE 2 END AS route,
               count(*) AS n, count(DISTINCT s.v_h) AS reposters
        FROM sr s JOIN ev e ON s.author_h = e.author_h
        WHERE s.t >= e.t_ev - {D0 * W} AND s.t < e.t_ev + {POST * W} AND s.v_h <> e.p_h
        GROUP BY 1, 2, 3""")
    con.execute(f"""CREATE TABLE uniq AS
        SELECT e.eid, wk(s.t, e.t_ev) AS w, count(DISTINCT s.v_h) AS reposters
        FROM sr s JOIN ev e ON s.author_h = e.author_h
        WHERE s.t >= e.t_ev - {D0 * W} AND s.t < e.t_ev + {POST * W} AND s.v_h <> e.p_h
        GROUP BY 1, 2""")
    for name, out in (('ev', 'src_events'), ('pan', 'src_pan'), ('uniq', 'src_uniq')):
        con.execute(f"COPY {name} TO '{WORK / (out + '.parquet')}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    res['rows'] = {name: n(name) for name in ('ev', 'pan', 'uniq')}
    (OUT / 'src_panel.json').write_text(json.dumps(res, indent=1))
    say(f'done: {res["rows"]}')


if __name__ == '__main__':
    main()
