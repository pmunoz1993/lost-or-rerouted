"""Extraction for «removing a relay». It reads the slim repost table twice.

A relay is an account through which other accounts repost: the `via` field of a repost names the repost it was made
through, and that record stays in the receiver's repository when the relay's account disappears. This script puts in
the working directory everything the event study needs, so that few later steps have to read the large table again:

  acct.parquet   one row per account known to the crawl: did_h, cls (alive, takedown, deactivated, not_found,
                 unknown), member (1 or 2: its repository was downloaded; 0: only its profile was read), fetched_us (date of either)
  td.parquet     taken-down relays with a dated !takedown label (from the sizing pilot): p_h, label_us and counts
  tv.parquet     every repost made through one of those relays: v_h, ih, author_h, t, p_h
  rr.parquet     every repost since June 2025 of the receivers with MIN_PAIR or more reposts through one such relay
  records/extract.json   counts

Identifiers are 64-bit hashes of the DIDs (DuckDB's hash(), as in the slim table); no DID or handle is written.
"""
import datetime
import json
import sqlite3
import time
from pathlib import Path

import duckdb
import pyarrow as pa

HERE = Path(__file__).resolve().parent.parent
SLIM = HERE / 'work/slim/reposts_slim.parquet'
PILOT = HERE / 'records/pilot/relays.parquet'
STATE = HERE / 'input/accounts.sqlite'
OUT = HERE / 'records'
WORK = Path('work')
MIN_PAIR = 10          # loosest rule that any later design will use: 10 reposts through the same relay, any dates


def utc(us):
    return datetime.datetime.fromtimestamp(us / 1e6, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'tmp').mkdir(exist_ok=True)
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '4GB', 'temp_directory': str(WORK / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    res = {}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)

    # 1. accounts known to the crawl, with their state when the crawl saw them
    con.execute('CREATE TABLE a_raw(did VARCHAR, status VARCHAR, reason VARCHAR, member INTEGER, fetched BIGINT)')
    st = sqlite3.connect(f'file:{STATE}?mode=ro', uri=True)
    cur = st.execute('SELECT did, status, gone_reason, member, fetched_at FROM acct')
    n = 0
    while True:
        rows = cur.fetchmany(250_000)
        if not rows:
            break
        did, status, reason, member, fetched = zip(*rows)
        chunk = pa.table({'did': pa.array(did, pa.string()), 'status': pa.array(status, pa.string()),  # noqa: F841 (read by DuckDB)
                          'reason': pa.array(reason, pa.string()), 'member': pa.array(member, pa.int64()),
                          'fetched': pa.array(fetched, pa.int64())})
        con.execute('INSERT INTO a_raw SELECT did, status, reason, CAST(member AS INTEGER), fetched FROM chunk')
        n += len(rows)
    st.close()
    res['accounts_known'] = n
    res['accounts_by_status'] = {f'{s}|{r}': c for s, r, c in con.execute(
        "SELECT status, coalesce(reason, '-'), count(*) FROM a_raw GROUP BY 1, 2 ORDER BY 3 DESC").fetchall()}
    say(f'accounts read: {n:,}; by status|reason: {res["accounts_by_status"]}')
    con.execute("""CREATE TABLE acct AS SELECT hash(did) AS did_h,
                          CASE WHEN reason IN ('takedown', 'deactivated', 'not_found') THEN reason
                               WHEN status IN ('done', 'outside', 'outside_bio') OR reason = 'alive' THEN 'alive'
                               ELSE 'unknown' END AS cls,
                          member, CASE WHEN fetched < 100000000000 THEN fetched * 1000000 ELSE fetched * 1000 END AS fetched_us
                   FROM a_raw""")
    con.execute('DROP TABLE a_raw')
    res['accounts_by_class'] = dict(con.execute('SELECT cls, count(*) FROM acct GROUP BY 1 ORDER BY 2 DESC').fetchall())
    lo, hi = con.execute("SELECT min(fetched_us), max(fetched_us) FROM acct WHERE cls = 'alive' AND member IN (1, 2) AND fetched_us > 0").fetchone()
    res['downloads_first_last_utc'] = [utc(lo), utc(hi)] if lo else None
    con.execute(f"COPY acct TO '{WORK / 'acct.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    say(f'accounts by class: {res["accounts_by_class"]}; downloads between {res["downloads_first_last_utc"]}')

    # 2. taken-down relays with a dated label
    con.execute(f"""CREATE TABLE td AS SELECT p_h, label_us, children, receivers, first_child_us, last_child_us
                    FROM read_parquet('{PILOT}') WHERE reason = 'takedown' AND label_us IS NOT NULL""")
    con.execute(f"COPY td TO '{WORK / 'td.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    res['dated_takedown_relays'] = con.execute('SELECT count(*) FROM td').fetchone()[0]
    say(f'dated taken-down relays: {res["dated_takedown_relays"]:,}')

    # 3. first pass over the slim table: reposts made through those relays
    con.execute(f"""COPY (SELECT r.did_h AS v_h, r.ih, r.author_h, r.tid_us AS t, r.via_parent_h AS p_h
                          FROM read_parquet('{SLIM}') r JOIN td ON td.p_h = r.via_parent_h)
                    TO '{WORK / 'tv.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    res['reposts_through_dated_takedown_relays'] = con.execute(f"SELECT count(*) FROM read_parquet('{WORK / 'tv.parquet'}')").fetchone()[0]
    say(f'pass 1 done: {res["reposts_through_dated_takedown_relays"]:,} reposts through dated taken-down relays')
    con.execute(f"""CREATE TABLE v AS SELECT DISTINCT v_h FROM (SELECT v_h, p_h FROM read_parquet('{WORK / 'tv.parquet'}')
                                                                GROUP BY 1, 2 HAVING count(*) >= {MIN_PAIR})""")
    res['pairs_with_min'] = con.execute(f"""SELECT count(*) FROM (SELECT v_h, p_h FROM read_parquet('{WORK / 'tv.parquet'}')
                                                                  GROUP BY 1, 2 HAVING count(*) >= {MIN_PAIR})""").fetchone()[0]
    res['receivers'] = con.execute('SELECT count(*) FROM v').fetchone()[0]
    say(f'pairs with {MIN_PAIR}+ reposts: {res["pairs_with_min"]:,}; receivers: {res["receivers"]:,}')

    # 4. second pass: every repost of those receivers
    con.execute(f"""COPY (SELECT r.did_h AS v_h, r.ih, r.author_h, r.tid_us AS t, r.via_parent_h AS p_h
                          FROM read_parquet('{SLIM}') r JOIN v ON v.v_h = r.did_h)
                    TO '{WORK / 'rr.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 1000000)""")
    n_rr, n_v, n_via, t_lo, t_hi = con.execute(f"""SELECT count(*), count(DISTINCT v_h), count(p_h), min(t), max(t)
                                                    FROM read_parquet('{WORK / 'rr.parquet'}')""").fetchone()
    res.update(reposts_of_receivers=n_rr, receivers_found=n_v, of_which_with_via=n_via,
               first_last_repost_utc=[utc(t_lo), utc(t_hi)])
    say(f'pass 2 done: {n_rr:,} reposts of {n_v:,} receivers, {n_via:,} with via; from {res["first_last_repost_utc"]}')
    (OUT / 'extract.json').write_text(json.dumps(res, indent=1))
    say('done')


if __name__ == '__main__':
    main()
