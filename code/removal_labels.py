"""Moderation labels of the vanished relays: which labels they carry, from which labeler and when.

Purpose: date the taken-down relays that have no !takedown label in the stream (388 relays with 657,438 recorded
transmissions in the sizing pilot), and describe what kind of accounts the taken-down relays are.
Output (working directory): relay_labels.parquet  p_h, labeler_h, val, neg, cts_us   (account-level labels only)
        records/labels.json            counts
"""
import json
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
LABELS = HERE / 'input/labels'
PILOT = HERE / 'records/pilot/relays.parquet'
WORK = Path('work')
OUT = HERE / 'records'


def main():
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '3GB', 'temp_directory': str(WORK / 'tmp')})
    t0 = time.time()
    con.execute(f"CREATE TABLE rel AS SELECT p_h, reason, children, receivers, first_child_us, last_child_us, label_us FROM read_parquet('{PILOT}')")
    con.execute(f"""CREATE TABLE lab AS
        SELECT r.p_h, hash(l.src) AS labeler_h, l.val, coalesce(l.neg, FALSE) AS neg, epoch_us(try_cast(l.cts AS TIMESTAMPTZ)) AS cts_us
        FROM read_parquet('{LABELS}/*.parquet', union_by_name = true) l JOIN rel r ON r.p_h = hash(l.uri)
        WHERE l.uri LIKE 'did:%'""")
    con.execute(f"COPY lab TO '{WORK / 'relay_labels.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    res = {'label_rows': con.execute('SELECT count(*) FROM lab').fetchone()[0],
           'relays_with_any_label': dict(con.execute('SELECT r.reason, count(DISTINCT r.p_h) FROM rel r JOIN lab USING (p_h) GROUP BY 1').fetchall()),
           'relays': dict(con.execute('SELECT reason, count(*) FROM rel GROUP BY 1').fetchall())}
    res['labelers'] = con.execute('SELECT count(DISTINCT labeler_h) FROM lab').fetchone()[0]
    res['values_on_taken_down_relays'] = dict(con.execute("""SELECT val || CASE WHEN neg THEN ' (negated)' ELSE '' END, count(DISTINCT p_h)
        FROM lab JOIN rel USING (p_h) WHERE reason = 'takedown' GROUP BY 1 ORDER BY 2 DESC LIMIT 25""").fetchall())
    # the taken-down relays without a dated !takedown label
    con.execute("CREATE TABLE und AS SELECT * FROM rel WHERE reason = 'takedown' AND label_us IS NULL")
    res['undated'] = {'relays': con.execute('SELECT count(*) FROM und').fetchone()[0],
                      'transmissions': int(con.execute('SELECT sum(children) FROM und').fetchone()[0]),
                      'with_any_label': con.execute('SELECT count(DISTINCT p_h) FROM und JOIN lab USING (p_h)').fetchone()[0],
                      'values': dict(con.execute("""SELECT val || CASE WHEN neg THEN ' (negated)' ELSE '' END, count(DISTINCT p_h)
                                                    FROM lab JOIN und USING (p_h) GROUP BY 1 ORDER BY 2 DESC LIMIT 15""").fetchall()),
                      'children_quantiles': [float(x) for x in con.execute('SELECT quantile_cont(children, [0.5, 0.9, 0.99, 1.0]) FROM und').fetchone()[0]],
                      'last_child_month': dict(con.execute("""SELECT strftime(make_timestamp(last_child_us), '%Y-%m'), count(*) FROM und
                                                              WHERE children >= 100 GROUP BY 1 ORDER BY 1""").fetchall())}
    # for the dated ones: how sharp is «last recorded transmission» as a date, by how busy the relay was at the end
    res['dated_gap_days_last_child_to_label_by_children'] = {
        str(k): [round(float(x), 2) for x in v] for k, v in con.execute("""SELECT CASE WHEN children < 100 THEN '10-99' WHEN children < 1000 THEN '100-999' ELSE '1000+' END,
               quantile_cont((label_us - last_child_us) / 86400e6, [0.1, 0.5, 0.9, 0.99]) FROM rel
               WHERE reason = 'takedown' AND label_us IS NOT NULL AND children >= 10 GROUP BY 1""").fetchall()}
    # other labels before the takedown (dated relays): how long before, by value
    res['labels_before_takedown'] = {v: {'relays': n, 'median_days_before': round(float(d), 1)} for v, n, d in con.execute("""
        SELECT l.val, count(DISTINCT l.p_h), median((r.label_us - l.cts_us) / 86400e6)
        FROM lab l JOIN rel r USING (p_h) WHERE r.reason = 'takedown' AND r.label_us IS NOT NULL AND NOT l.neg AND l.val <> '!takedown' AND l.cts_us < r.label_us
        GROUP BY 1 ORDER BY 2 DESC LIMIT 15""").fetchall()}
    (OUT / 'labels.json').write_text(json.dumps(res, indent=1))
    print(f'{time.time() - t0:.0f} s', json.dumps(res, indent=1), flush=True)


if __name__ == '__main__':
    main()
