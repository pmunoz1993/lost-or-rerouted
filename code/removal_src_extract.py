"""Extraction for the source side of «removing a relay». It reads the slim repost table twice.

Question: when a relay is taken down, how much reach do the authors it amplified lose? Unit: (source, relay) with a
relevant dependence, that is, a share of the source's reposts that came through the relay. Reach is counted over the
accounts whose repositories were downloaded (about a million).

Two scans of the slim table:
  1. two columns only (author, via parent): totals per author for the candidate authors (those with MIN_AR or more
     reposts through one dated taken-down relay) and for a 1-in-SAMPLE sample of all authors; for the sample, also the
     count per via parent, to find sources that depend on a relay that stays alive (controls).
  2. all columns: every repost of the posts of the selected authors.

Outputs in the working directory, hashed ids only:
  src_totals.parquet   author_h, p_h (NULL = total row or no via), n, n_via
  src_pairs.parquet    selected (author, relay) pairs: kind (td = dated taken-down relay, alive), n_ar, n_total, share
  sr.parquet           every repost of the selected authors' posts: v_h, ih, author_h, t, p_h
  records/src_extract.json   counts
"""
import json
import os
import time
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent.parent
SLIM = Path(os.environ.get('REMOVAL_SLIM', HERE / 'work/slim/reposts_slim.parquet'))
WORK = Path(os.environ.get('REMOVAL_WORK', 'work'))
OUT = Path(os.environ.get('REMOVAL_OUT', HERE / 'records'))
MIN_AR = 10            # reposts of the author's posts through the relay, any dates (loose: windows are applied later)
MIN_SHARE = 0.03       # of all reposts of the author's posts, any dates (loose)
SAMPLE = int(os.environ.get('REMOVAL_SAMPLE', 16))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (WORK / 'tmp').mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(config={'threads': 2, 'memory_limit': '5GB', 'temp_directory': str(WORK / 'tmp')})
    con.execute('SET preserve_insertion_order = false')
    t0 = time.time()
    res = {'min_reposts_through_relay': MIN_AR, 'min_share': MIN_SHARE, 'author_sample_one_in': SAMPLE}

    def say(msg):
        print(f'{time.time() - t0:7.0f} s  {msg}', flush=True)

    con.execute(f"CREATE TABLE acct AS SELECT did_h, cls FROM read_parquet('{WORK / 'acct.parquet'}')")
    con.execute(f"""CREATE TABLE ar AS SELECT author_h, p_h, count(*) AS n_ar FROM read_parquet('{WORK / 'tv.parquet'}')
                    WHERE author_h <> p_h GROUP BY 1, 2 HAVING count(*) >= {MIN_AR}""")
    con.execute('CREATE TABLE cand AS SELECT DISTINCT author_h FROM ar')
    res['candidate_pairs_taken_down'] = con.execute('SELECT count(*) FROM ar').fetchone()[0]
    res['candidate_authors'] = con.execute('SELECT count(*) FROM cand').fetchone()[0]
    say(f'(author, taken-down relay) pairs with {MIN_AR}+ reposts: {res["candidate_pairs_taken_down"]:,}; authors: {res["candidate_authors"]:,}')

    # 1. first scan, two columns
    con.execute(f"""CREATE TABLE tot AS
        SELECT r.author_h, CASE WHEN hash(r.author_h) % {SAMPLE} = 3 THEN r.via_parent_h END AS p_h, count(*) AS n, count(r.via_parent_h) AS n_via
        FROM read_parquet('{SLIM}') r LEFT JOIN cand c ON c.author_h = r.author_h
        WHERE hash(r.author_h) % {SAMPLE} = 3 OR c.author_h IS NOT NULL GROUP BY 1, 2""")
    con.execute(f"COPY tot TO '{WORK / 'src_totals.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    con.execute('CREATE TABLE au AS SELECT author_h, sum(n) AS n_total, sum(n_via) AS n_via FROM tot GROUP BY 1')
    res['authors_with_totals'] = con.execute('SELECT count(*) FROM au').fetchone()[0]
    res['sampled_authors'] = con.execute(f'SELECT count(*) FROM au WHERE hash(author_h) % {SAMPLE} = 3').fetchone()[0]
    say(f'scan 1 done: totals for {res["authors_with_totals"]:,} authors ({res["sampled_authors"]:,} in the sample); rows {con.execute("SELECT count(*) FROM tot").fetchone()[0]:,}')

    # 2. selected pairs: taken-down relays, and alive relays from the sample
    con.execute(f"""CREATE TABLE pairs AS
        SELECT 'td' AS kind, ar.author_h, ar.p_h, ar.n_ar, au.n_total, ar.n_ar / au.n_total AS share
        FROM ar JOIN au USING (author_h) JOIN acct a ON a.did_h = ar.author_h
        WHERE a.cls = 'alive' AND ar.n_ar >= {MIN_SHARE} * au.n_total
        UNION ALL
        SELECT 'alive', t.author_h, t.p_h, t.n, au.n_total, t.n / au.n_total
        FROM tot t JOIN au USING (author_h) JOIN acct a ON a.did_h = t.author_h JOIN acct b ON b.did_h = t.p_h
        WHERE t.p_h IS NOT NULL AND t.p_h <> t.author_h AND a.cls = 'alive' AND b.cls = 'alive'
          AND t.n >= {MIN_AR} AND t.n >= {MIN_SHARE} * au.n_total""")
    con.execute(f"COPY pairs TO '{WORK / 'src_pairs.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD)")
    con.execute('CREATE TABLE sel AS SELECT DISTINCT author_h FROM pairs')
    res['pairs'] = dict(con.execute('SELECT kind, count(*) FROM pairs GROUP BY 1').fetchall())
    res['authors_selected'] = con.execute('SELECT count(*) FROM sel').fetchone()[0]
    res['reposts_expected'] = int(con.execute('SELECT coalesce(sum(n_total), 0) FROM au JOIN sel USING (author_h)').fetchone()[0])
    res['share_quantiles_td'] = [float(x) for x in con.execute(
        "SELECT quantile_cont(share, [0.25, 0.5, 0.75, 0.95]) FROM pairs WHERE kind = 'td'").fetchone()[0] or []]
    say(f'pairs selected: {res["pairs"]}; authors {res["authors_selected"]:,}; reposts to extract {res["reposts_expected"]:,}; '
        f'share quartiles (taken down): {res["share_quantiles_td"]}')

    # 3. second scan: every repost of the selected authors' posts
    con.execute(f"""COPY (SELECT r.did_h AS v_h, r.ih, r.author_h, r.tid_us AS t, r.via_parent_h AS p_h
                          FROM read_parquet('{SLIM}') r JOIN sel ON sel.author_h = r.author_h)
                    TO '{WORK / 'sr.parquet'}' (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 1000000)""")
    res['reposts_extracted'] = con.execute(f"SELECT count(*) FROM read_parquet('{WORK / 'sr.parquet'}')").fetchone()[0]
    say(f'scan 2 done: {res["reposts_extracted"]:,} reposts')
    (OUT / 'src_extract.json').write_text(json.dumps(res, indent=1))
    say('done')


if __name__ == '__main__':
    main()
