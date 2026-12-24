"""The slim repost table: every repost of the crawl from two days before 2025-06-01 to 2026-10-15, with 64-bit hashes of the account, the post,
the post's author and, when the repost names the repost it was made through, that repost's account.

Reads input/reposts (42.5 GB) and writes <work>/slim/reposts_slim.parquet (about 19 GB). In the data of the article:
1,059,610,835 reposts, 332,409,230 of them with `via`.
"""
from datetime import datetime, timezone
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
INPUT = HERE / 'input'
WORK = Path(os.environ.get('REMOVAL_WORK', 'work'))
OUT = WORK / 'slim'
US = 10**6
START = int(datetime(2025, 6, 1, tzinfo=timezone.utc).timestamp()) * US
END = int(datetime(2026, 10, 15, tzinfo=timezone.utc).timestamp()) * US
LOOKBACK = START - 2 * 86400 * US
EXPECTED = (1059610835, 332409230)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (WORK / 'tmp').mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': int(os.environ.get('REMOVAL_THREADS', 3)), 'memory_limit': os.environ.get('REMOVAL_MEM', '5GB'),
                                 'temp_directory': str(WORK / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    target = OUT / 'reposts_slim.parquet'
    part = OUT / 'reposts_slim.parquet.part'
    con.execute(f"""COPY (SELECT hash(did) AS did_h, hash(subject) AS ih, hash(split_part(subject, '/', 3)) AS author_h, tid_us,
                                 CASE WHEN via LIKE 'at://%/app.bsky.feed.repost/%' THEN hash(split_part(via, '/', 3)) END AS via_parent_h
                          FROM read_parquet('{INPUT}/reposts/*.parquet', union_by_name = true)
                          WHERE tid_us >= {LOOKBACK} AND tid_us < {END} AND subject LIKE 'at://%/app.bsky.feed.post/%')
                    TO '{part}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
    got = con.execute(f"SELECT count(*), count(via_parent_h) FROM read_parquet('{part}')").fetchone()
    ok = tuple(got) == EXPECTED
    print(f'{time.time() - t0:8.0f} s  reposts and reposts with via: {got}; in the article {EXPECTED}: {"the same" if ok else "DIFFERENT, another crawl"}', flush=True)
    (HERE / 'records/slim.json').write_text(json.dumps({'rows': got[0], 'with_via': got[1], 'as_in_the_article': ok, 'seconds': round(time.time() - t0)}, indent=1))
    part.rename(target)


if __name__ == '__main__':
    main()
