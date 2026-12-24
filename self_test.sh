#!/bin/bash
# Simulated tables with a known answer through the receivers' side, and the article's numbers and figures from the aggregate results.
cd "$(dirname "$0")" || exit 1
PY=${PYTHON:-python3}
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export OPENBLAS_NUM_THREADS=1 REMOVAL_THREADS=2 REMOVAL_MEM=2GB REMOVAL_BOOT=1000 REMOVAL_AGG="$T/results"

simulate() {                                                     # experiment, seed, rerouted share, reposts by others asked of a relay before the date
  local d="$T/$1"
  export REMOVAL_WORK="$d" REMOVAL_PANEL="$d/panel" REMOVAL_OUT="$d/records" REMOVAL_SLIM="$d/slim.parquet" REMOVAL_ACCT="$d/acct.parquet" REMOVAL_LATE=$4
  $PY code/removal_synth.py "$d" "$2" "$3" "$1" && $PY code/removal_panel.py > "$d/panel.log" 2>&1 && $PY code/removal_synth_check.py "$d" "$d/panel" &&
  $PY code/removal_main.py "$1" "$d/panel" main,weeks,checks,periods,habit,net,volume,routes,predict,size > "$d/main.log" 2>&1
}

echo "1. simulated tables, panel, estimates against the truth (a couple of minutes)"
simulate departures 9 0.25 10 > "$T/departures.txt" 2>&1 & a=$!
simulate takedowns 10 0 0 > "$T/takedowns.txt" 2>&1 & b=$!
wait $a; ra=$?; wait $b; rb=$?
for x in departures takedowns; do echo; echo "$x"; cat "$T/$x.txt"; done
[ $ra = 0 ] && [ $rb = 0 ] || { echo "WRONG: see above"; tail -n 5 "$T"/*/*.log; trap - EXIT; echo "files left in $T"; exit 1; }
REMOVAL_WORK="$T/takedowns" REMOVAL_ACCT="$T/takedowns/acct.parquet" $PY code/removal_main.py both takedowns="$T/takedowns/panel",departures="$T/departures/panel" together > "$T/both.log" 2>&1 ||
  { echo "WRONG: the two experiments together"; tail -n 5 "$T/both.log"; exit 1; }
unset REMOVAL_AGG
echo; echo "2. numbers and figures of the article from the aggregate results"
$PY code/paper3_numbers.py | head -n 1 && $PY code/paper3_figures.py en | tr '\n' ' ' && echo && echo "all good: see paper/numbers.tex and paper/figures/"
