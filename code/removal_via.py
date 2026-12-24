"""The field `via` over time and by kind of account: one pass over the slim repost table (three columns).

  months      reposts and reposts with `via`, by month
  kinds       the same by kind of account: network (Spanish or Catalan), frontier
  users       accounts with 100 or more reposts since September 2025: how many never wrote the field, and quantiles of its share. An application
              that does not write it, or a user who only reposts from the author's own post, shows up as zero.
  crawl       repositories downloaded, by kind of account
Output: results/via.json (counts only). «python removal_via.py crawl» redoes only the last one, which does not need the repost table.
"""
import json
import os
import sys
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
MAIN = Path(os.environ.get('REMOVAL_WORK', 'work'))
SLIM = os.environ.get('REMOVAL_SLIM', str(MAIN / 'slim/reposts_slim.parquet'))
OUT = Path(os.environ.get('REMOVAL_AGG', HERE / 'results'))


def crawl(con):
    r = con.execute(f"SELECT member, count(*) FROM read_parquet('{MAIN / 'acct.parquet'}') WHERE cls = 'alive' AND member IN (1, 2) GROUP BY 1 ORDER BY 1").fetchall()
    return {{1: 'members', 2: 'frontier'}[int(k)]: int(n) for k, n in r}


def main():
    t0 = time.time()
    if sys.argv[1:] == ['crawl']:
        res = json.loads((OUT / 'via.json').read_text())
        res['crawl'] = crawl(duckdb.connect())
        (OUT / 'via.json').write_text(json.dumps(res, indent=1))
        print(res['crawl'])
        return
    OUT.mkdir(parents=True, exist_ok=True)
    (MAIN / 'tmp').mkdir(exist_ok=True)
    con = duckdb.connect(config={'threads': 1, 'memory_limit': os.environ.get('REMOVAL_MEM', '4GB'), 'temp_directory': str(MAIN / 'tmp')})      # one reader, in order
    con.execute(f"""CREATE TABLE a AS SELECT did_h, CAST(floor((tid_us - 1748736000000000) / {7 * 86400e6}) AS SMALLINT) AS wk, count(*)::INTEGER AS n, count(via_parent_h)::INTEGER AS v
                    FROM read_parquet('{SLIM}') GROUP BY 1, 2""")                                                            # weeks from 1 June 2025
    print(f'{time.time() - t0:.0f} s, account-weeks {con.execute("SELECT count(*) FROM a").fetchone()[0]:,}', flush=True)
    res = {}
    res['months'] = {m: {'reposts': int(n), 'with_via': int(v)} for m, n, v in con.execute(
        "SELECT strftime(make_timestamp(1748736000000000 + wk::BIGINT * 604800000000), '%Y-%m') AS m, sum(n), sum(v) FROM a GROUP BY 1 ORDER BY 1").fetchall()}
    res['weeks'] = [[int(w), int(n), int(v)] for w, n, v in con.execute('SELECT wk, sum(n), sum(v) FROM a GROUP BY 1 ORDER BY 1').fetchall()]
    con.execute(f"CREATE TABLE m AS SELECT did_h, max(member) AS member FROM read_parquet('{MAIN / 'acct.parquet'}') GROUP BY 1")
    res['kinds'] = {str(k): {'accounts': int(c), 'reposts': int(n), 'with_via': int(v)} for k, c, n, v in con.execute(
        'SELECT coalesce(m.member, -1), count(DISTINCT a.did_h), sum(n), sum(v) FROM a LEFT JOIN m USING (did_h) GROUP BY 1 ORDER BY 1').fetchall()}
    r = con.execute("""SELECT count(*), count(*) FILTER (WHERE v = 0), sum(n), sum(n) FILTER (WHERE v = 0), quantile_cont(v / n, [0.05, 0.25, 0.5, 0.75, 0.95])
                       FROM (SELECT did_h, sum(n) AS n, sum(v) AS v FROM a WHERE wk >= 13 GROUP BY 1 HAVING sum(n) >= 100)""").fetchone()
    res['users'] = {'accounts': int(r[0]), 'never_wrote_it': int(r[1]), 'reposts': int(r[2]), 'reposts_of_those': int(r[3] or 0), 'share_with_via_p5_p25_p50_p75_p95': [float(x) for x in r[4]]}
    res['crawl'] = crawl(con)
    (OUT / 'via.json').write_text(json.dumps(res, indent=1))
    print(f'{time.time() - t0:.0f} s', json.dumps({k: res[k] for k in ('months', 'kinds', 'users')}), flush=True)


if __name__ == '__main__':
    main()
