"""Sizing pilot for «removing a relay»: recorded transmissions that went through accounts that later disappeared.

Whole crawl (slim repost table of removal_slim.py, 1,060 M reposts since June 2025): reposts whose via names
an account that the crawl later found gone (takedown, deactivated, deleted), per reason and per relay; and whether
takedowns can be dated with the moderation label stream (!takedown labels on accounts).
Output: records/pilot/relays.parquet (one row per vanished relay, hashed id) and removal_pilot.json (aggregates).
"""
import json
import sqlite3
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
OUT = HERE / 'records/pilot'
SLIM = HERE / 'work/slim/reposts_slim.parquet'
LABELS = HERE / 'input/labels'
WORK = Path('work/tmp_pilot')


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '5GB', 'temp_directory': str(WORK)})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    st = sqlite3.connect(f"file:{HERE / 'input/accounts.sqlite'}?mode=ro", uri=True)
    gone = [(d, r or ('unreviewed' if s == 'gone' else 'error')) for d, s, r in st.execute(
        "SELECT did, status, gone_reason FROM acct WHERE status IN ('gone', 'error') OR gone_reason IS NOT NULL")]
    st.close()
    con.execute('CREATE TABLE gone(did VARCHAR, reason VARCHAR)')
    con.executemany('INSERT INTO gone VALUES (?, ?)', gone) if len(gone) < 50000 else con.execute('INSERT INTO gone SELECT * FROM (SELECT unnest(?) AS did, unnest(?) AS reason)', [[g[0] for g in gone], [g[1] for g in gone]])
    con.execute("CREATE TABLE g AS SELECT did, hash(did) AS did_h, reason FROM gone WHERE reason IN ('takedown', 'deactivated', 'not_found')")
    print(f'{time.time() - t0:6.0f} s  vanished accounts known to the crawl:', con.execute('SELECT reason, count(*) FROM g GROUP BY 1 ORDER BY 2 DESC').fetchall(), flush=True)
    # reposts made through a vanished account (first repost of each post by each receiver)
    con.execute(f"""CREATE TABLE tr AS SELECT r.did_h AS v_h, r.ih, r.via_parent_h AS p_h, min(r.tid_us) AS t
                    FROM read_parquet('{SLIM}') r JOIN g ON g.did_h = r.via_parent_h GROUP BY 1, 2, 3""")
    print(f'{time.time() - t0:6.0f} s  transmissions through vanished accounts:', con.execute('SELECT count(*) FROM tr').fetchone()[0], flush=True)
    con.execute("""CREATE TABLE relays AS SELECT g.did, tr.p_h, g.reason, count(*) AS children, count(DISTINCT tr.v_h) AS receivers,
                          min(tr.t) AS first_child_us, max(tr.t) AS last_child_us
                   FROM tr JOIN g ON g.did_h = tr.p_h GROUP BY 1, 2, 3""")
    # takedown dates from the moderation label stream
    con.execute(f"""CREATE TABLE td AS SELECT uri AS did, min(cts) AS first_label, count(*) AS n FROM read_parquet('{LABELS}/*.parquet', union_by_name = true)
                    WHERE val = '!takedown' AND uri LIKE 'did:%' AND coalesce(neg, false) = false GROUP BY 1""")
    print(f'{time.time() - t0:6.0f} s  accounts with a !takedown label in the stream:', con.execute('SELECT count(*), min(first_label), max(first_label) FROM td').fetchone(), flush=True)
    con.execute("""CREATE TABLE out AS SELECT r.p_h, r.reason, r.children, r.receivers, r.first_child_us, r.last_child_us,
                          epoch_us(try_cast(td.first_label AS TIMESTAMPTZ)) AS label_us
                   FROM relays r LEFT JOIN td ON td.did = r.did""")
    con.execute(f"COPY out TO '{OUT / 'relays.parquet'}' (FORMAT PARQUET)")
    res = {'transmissions_through_vanished_accounts': con.execute('SELECT count(*) FROM tr').fetchone()[0],
           'receivers_involved': con.execute('SELECT count(DISTINCT v_h) FROM tr').fetchone()[0], 'by_reason': {}}
    for reason, relays, children, big, huge, dated in con.execute("""SELECT reason, count(*), sum(children), count(*) FILTER (WHERE children >= 100),
            count(*) FILTER (WHERE children >= 1000), count(*) FILTER (WHERE label_us IS NOT NULL) FROM out GROUP BY 1 ORDER BY 3 DESC""").fetchall():
        res['by_reason'][reason] = {'relays': relays, 'transmissions': int(children), 'relays_100+': big, 'relays_1000+': huge, 'relays_with_takedown_label_date': dated}
    # relays that matter for an event study: 100+ children, several receivers
    res['relays_100+_children_and_20+_receivers'] = dict(con.execute("SELECT reason, count(*) FROM out WHERE children >= 100 AND receivers >= 20 GROUP BY 1").fetchall())
    res['dyads_receiver_relay_with_10+_transmissions'] = dict(con.execute("""SELECT g.reason, count(*) FROM (SELECT v_h, p_h, count(*) AS n FROM tr GROUP BY 1, 2 HAVING count(*) >= 10) d
                                                                            JOIN g ON g.did_h = d.p_h GROUP BY 1""").fetchall())
    # is the label date consistent with the end of the relay's recorded activity? days from the last child to the label
    q = con.execute("""SELECT quantile_cont((label_us - last_child_us) / 86400e6, [0.1, 0.25, 0.5, 0.75, 0.9]), count(*)
                       FROM out WHERE reason = 'takedown' AND label_us IS NOT NULL AND children >= 100""").fetchone()
    res['takedown_days_from_last_child_to_label_quantiles_10_25_50_75_90'] = [round(x, 1) for x in q[0]] if q[0] else None
    res['takedown_relays_100+_dated'] = q[1]
    res['last_child_month_of_relays_100+'] = dict(con.execute("""SELECT strftime(make_timestamp(last_child_us), '%Y-%m') AS m, count(*) FROM out WHERE children >= 100 GROUP BY 1 ORDER BY 1""").fetchall())
    (OUT / 'removal_pilot.json').write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1), flush=True)


if __name__ == '__main__':
    main()
