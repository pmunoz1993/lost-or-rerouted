"""Extraction for the second natural experiment of «removing a relay»: accounts that left (deactivated or deleted).

Same shape as removal_extract.py, for relays whose account was found deactivated or deleted by the crawl. These have
no dated label; the date of the event is the relay's last recorded transmission, and only relays that were busy until
the end are kept (MIN_LATE or more transmissions in the 28 days up to the last one), so that the stop is abrupt.
Among dated taken-down relays the last transmission comes a median of 0.2 to 0.8 days before the label.

It reads the slim repost table twice. Outputs in <work>/exits/:
  tv.parquet       every repost made through one of those relays
  td.parquet       the relays kept: p_h, label_us (last transmission + 1 microsecond), reason, counts
  rr_new.parquet   every repost of the receivers with MIN_PAIR or more reposts through one such relay that are not
                   already in the main rr.parquet
  acct.parquet     link to the main one
"""
import datetime
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
SLIM = Path(os.environ.get('REMOVAL_SLIM', HERE / 'work/slim/reposts_slim.parquet'))
PILOT = Path(os.environ.get('REMOVAL_PILOT', HERE / 'records/pilot/relays.parquet'))
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
WORK = MAIN / 'exits'
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))
REASONS = os.environ.get('REMOVAL_EXIT_REASONS', "'deactivated', 'not_found'")
MIN_PAIR = 10
MIN_CHILDREN = 20          # transmissions recorded through the relay, any dates (loose)
MIN_LATE = 10              # transmissions in the 28 days up to the last one
DAY = 86400 * 1_000_000


def utc(us):
    return datetime.datetime.fromtimestamp(us / 1e6, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (WORK / 'tmp').mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '4GB', 'temp_directory': str(WORK / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    res = {'reasons': REASONS, 'min_children': MIN_CHILDREN, 'min_late': MIN_LATE}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)

    con.execute(f"""CREATE TABLE ex AS SELECT p_h, reason, children, receivers FROM read_parquet('{PILOT}')
                    WHERE reason IN ({REASONS}) AND children >= {MIN_CHILDREN}""")
    res['candidate_relays'] = dict(con.execute('SELECT reason, count(*) FROM ex GROUP BY 1').fetchall())
    say(f'relays that left with {MIN_CHILDREN}+ recorded transmissions: {res["candidate_relays"]}')

    # 1. first pass: reposts made through those relays
    con.execute(f"""COPY (SELECT r.did_h AS v_h, r.ih, r.author_h, r.tid_us AS t, r.via_parent_h AS p_h
                          FROM read_parquet('{SLIM}') r JOIN ex ON ex.p_h = r.via_parent_h)
                    TO '{WORK / 'tv_all.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    n_all = con.execute(f"SELECT count(*) FROM read_parquet('{WORK / 'tv_all.parquet'}')").fetchone()[0]
    say(f'pass 1 done: {n_all:,} reposts through them')
    # relays busy until the end: the date is the last recorded transmission
    con.execute(f"""CREATE TABLE td AS
        WITH last AS (SELECT p_h, max(t) AS t_last, min(t) AS t_first, count(*) AS n FROM read_parquet('{WORK / 'tv_all.parquet'}') GROUP BY 1),
             late AS (SELECT x.p_h, count(*) AS late FROM read_parquet('{WORK / 'tv_all.parquet'}') x JOIN last USING (p_h)
                      WHERE x.t > last.t_last - {28 * DAY} GROUP BY 1)
        SELECT last.p_h, last.t_last + 1 AS label_us, ex.reason, last.n AS children, ex.receivers, last.t_first AS first_child_us,
               last.t_last AS last_child_us, late.late AS late_children
        FROM last JOIN late USING (p_h) JOIN ex USING (p_h) WHERE late.late >= {MIN_LATE}""")
    con.execute(f"COPY td TO '{WORK / 'td.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    con.execute(f"""COPY (SELECT x.* FROM read_parquet('{WORK / 'tv_all.parquet'}') x JOIN td USING (p_h))
                    TO '{WORK / 'tv.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    res['relays_busy_until_the_end'] = dict(con.execute('SELECT reason, count(*) FROM td GROUP BY 1').fetchall())
    res['reposts_through_them'] = con.execute(f"SELECT count(*) FROM read_parquet('{WORK / 'tv.parquet'}')").fetchone()[0]
    res['exit_month'] = dict(con.execute("SELECT strftime(make_timestamp(label_us), '%Y-%m'), count(*) FROM td GROUP BY 1 ORDER BY 1").fetchall())
    say(f'relays busy until the end: {res["relays_busy_until_the_end"]}; reposts through them: {res["reposts_through_them"]:,}; by month of exit: {res["exit_month"]}')

    # 2. receivers with a habitual pair, and which of them are new
    con.execute(f"""CREATE TABLE v AS SELECT DISTINCT v_h FROM (SELECT v_h, p_h FROM read_parquet('{WORK / 'tv.parquet'}')
                                                                GROUP BY 1, 2 HAVING count(*) >= {MIN_PAIR})""")
    con.execute(f"""CREATE TABLE have AS SELECT DISTINCT v_h FROM (SELECT v_h, p_h FROM read_parquet('{MAIN / 'tv.parquet'}')
                                                                   GROUP BY 1, 2 HAVING count(*) >= {MIN_PAIR})""")
    con.execute('CREATE TABLE vnew AS SELECT v_h FROM v WHERE v_h NOT IN (SELECT v_h FROM have)')
    res['pairs_with_min'] = con.execute(f"""SELECT count(*) FROM (SELECT v_h, p_h FROM read_parquet('{WORK / 'tv.parquet'}')
                                                                  GROUP BY 1, 2 HAVING count(*) >= {MIN_PAIR})""").fetchone()[0]
    res['receivers'] = con.execute('SELECT count(*) FROM v').fetchone()[0]
    res['receivers_new'] = con.execute('SELECT count(*) FROM vnew').fetchone()[0]
    say(f'pairs with {MIN_PAIR}+ reposts: {res["pairs_with_min"]:,}; receivers: {res["receivers"]:,}, of which not yet extracted: {res["receivers_new"]:,}')

    # 3. second pass: every repost of the new receivers
    con.execute(f"""COPY (SELECT r.did_h AS v_h, r.ih, r.author_h, r.tid_us AS t, r.via_parent_h AS p_h
                          FROM read_parquet('{SLIM}') r JOIN vnew ON vnew.v_h = r.did_h)
                    TO '{WORK / 'rr_new.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 1000000)""")
    res['reposts_of_new_receivers'] = con.execute(f"SELECT count(*) FROM read_parquet('{WORK / 'rr_new.parquet'}')").fetchone()[0]
    say(f'pass 2 done: {res["reposts_of_new_receivers"]:,} reposts of the new receivers')
    link = WORK / 'acct.parquet'
    if not link.exists():
        link.symlink_to(MAIN / 'acct.parquet')
    (OUT / 'extract_exits.json').write_text(json.dumps(res, indent=1))
    say('done')


if __name__ == '__main__':
    main()
