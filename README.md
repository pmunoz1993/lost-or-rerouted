# Lost or rerouted? What happens to the flow through an account that disappears

Code and aggregate results of the article. On Bluesky a repost made from another repost names it in the field `via`. The study follows
pairs of a *receiver* and a *relay* (an account through which the receiver habitually reposted others) after the relay disappears, because
its owner leaves or because the moderation service takes it down, and measures whether what it carried is lost or arrives another way.

The code was developed with the assistance of an AI system (Claude, Anthropic).

## Check that it works

Python 3.12 or later. No data are needed, and it takes a couple of minutes.

```
pip install -r requirements.txt
bash self_test.sh
```

It simulates tables of reposts, dates of disappearance and account states with a known answer, for departures (a quarter of the flow is rerouted) and
for takedowns (none is). The scripts that form the pairs, choose the controls and compute the results run on them, and the estimates are compared with the
truth. Then it writes the numbers and the figures of the article again from the aggregate results.

Not covered by the test: the extraction from the crawl (`removal_slim.py`, `removal_pilot.py`, `removal_extract.py`, `removal_extract_exits.py`), the follows,
the authors' posts, the open routes, the successors and the authors' side.

## What is here

| Folder | Contents |
|---|---|
| `code/` | every script, each with a description of what it reads, does and writes |
| `results/` | aggregate results: estimates, intervals, curves. No account appears, not even as a hashed identifier |
| `records/` | counts logged by the extraction steps |
| `paper/` | where the numbers (`numbers.tex`, `numbers.json`) and the figures of the article are written |

`code/removal_matched.py` holds the estimator, Eqs. (1) and (2) of the article. Every figure on the receivers' side comes from it.

How to read the results:

- `takedowns_*.json` and `departures_*.json` have the results of each experiment, one file for each part of `removal_main.py`, and `together.json` those of both
  as one set of pairs.
- `A` or `T-A`: against other relays of the same receiver. `L` or `T-L`: against pairs whose relay disappears later. `L-B`: the placebo, twelve weeks in which
  nothing disappears. `A-B`: the relays that stay, in receivers that lost one.
- `expected`: loss if nothing is rerouted. `observed`: loss. `other_routes`: flow by the other routes over what the controls predict. `rerouted`: share of what the
  relay would have carried that arrives by another route; `authors_rerouted`, the same with each author counted once.
- `ci` is the 95 % bootstrap interval over relays.

The bootstrap replicates (75 MB) are not included. `removal_main.py` writes them in `results/draws/`, where the step `together` reads them.

## What is not here, and why

The tables with one row per account are not published. The records they come from are public, but the tables say which accounts post
content labelled as sexual and which were sanctioned. Hashing the identifiers would not protect anyone: the list of accounts is public, so
hashing it again reverses the hash. The tables can be rebuilt from the public records with this code.

## Rebuilding the tables

Inputs, as parquet files under `input/`: `reposts/` (did, rkey, tid_us, subject, via), `posts/` (did, rkey, tid_us, reply_to_did), `follows/` (did, subject,
tid_us) and `profiles/` (did, created_at), read from the public repositories of the AT Protocol; `labels/` (uri, val, neg, cts), the public label stream of
the moderation service; and `accounts.sqlite`, table `acct` (did, status, gone_reason, member, fetched_at), the state of each account at the time of the crawl.

Run everything from this folder. Each script describes its options at its top. The two experiments share the code and differ in where they start: the takedowns in
`work/`, the departures in `work/exits/`. Their panels are in `work/takedowns/` and `work/departures/`.

```
# 1. records to working tables
python code/removal_slim.py                              # every repost, with hashed identifiers
python code/removal_pilot.py                             # relays that disappeared, and the dates of the takedowns
python code/removal_extract.py                           # what the takedowns need
python code/removal_extract_exits.py                     # what the departures need
python code/removal_labels.py
python code/removal_adult.py

# 2. panels: treated pairs, controls and placebos; and the same for the authors' side
export REMOVAL_SLIM=work/slim/reposts_slim.parquet
REMOVAL_PANEL=work/takedowns python code/removal_panel.py
REMOVAL_WORK=work/exits REMOVAL_PANEL=work/departures REMOVAL_LATE=10 REMOVAL_RR=work/rr.parquet,work/exits/rr_new.parquet python code/removal_panel.py
for w in work work/exits; do REMOVAL_WORK=$w python code/removal_src_extract.py; REMOVAL_WORK=$w python code/removal_src_panel.py; done
python code/removal_src_tree.py
python code/removal_follows.py work/takedowns,work/departures scan,join
python code/removal_posts.py work/takedowns,work/departures,work,work/exits scan,windows

# 3. results
python code/removal_redundancy.py takedowns=work/takedowns,departures=work/departures sample,reposts,follows,lookup,stats
P=main,weeks,checks,periods,habit,net,groups,volume,routes,predict,size,supply,follows,open,activity
python code/removal_main.py takedowns work/takedowns $P
python code/removal_main.py departures work/departures $P
python code/removal_main.py both takedowns=work/takedowns,departures=work/departures together
python code/removal_successors.py takedowns=work/takedowns,departures=work/departures list,first,stats
python code/removal_via.py
python code/removal_mc.py
python code/removal_authors.py takedowns work
python code/removal_authors.py departures work/exits departures

# 4. numbers, tables and figures of the article
python code/paper3_numbers.py
python code/paper3_figures.py en
```
