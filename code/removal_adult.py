"""Accounts that post adult content: those with three or more posts that the moderation service labelled as sexual (one pass over the label stream).

The labels sexual, porn, nudity and sexual-figurative count; withdrawn labels do not. Output in the working directory: adult.parquet  h, posts
"""
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
LABELS = os.environ.get('REMOVAL_LABELS', str(HERE / 'input/labels/*.parquet'))
WORK = Path(os.environ.get('REMOVAL_WORK', 'work'))
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))


def main():
    t0 = time.time()
    (WORK / 'tmp').mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '4GB', 'temp_directory': str(WORK / 'tmp')})
    con.execute(f"""CREATE TABLE p AS SELECT hash(split_part(uri, '/', 3)) AS h, hash(uri) AS post, bool_or(coalesce(neg, FALSE)) AS withdrawn
                    FROM read_parquet('{LABELS}', union_by_name = true)
                    WHERE uri LIKE 'at://did:%' AND val IN ('sexual', 'porn', 'nudity', 'sexual-figurative') GROUP BY 1, 2""")
    con.execute(f"COPY (SELECT h, count(*) AS posts FROM p WHERE NOT withdrawn GROUP BY 1 HAVING count(*) >= 3 ORDER BY 1) TO '{WORK / 'adult.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    res = {'posts_labelled': con.execute('SELECT count(*) FROM p').fetchone()[0], 'accounts_with_any': con.execute('SELECT count(DISTINCT h) FROM p').fetchone()[0],
           'accounts_with_three_or_more': con.execute(f"SELECT count(*) FROM read_parquet('{WORK / 'adult.parquet'}')").fetchone()[0]}
    (OUT / 'adult.json').write_text(json.dumps(res, indent=1))
    print(f'{time.time() - t0:.0f} s', res, flush=True)


if __name__ == '__main__':
    main()
