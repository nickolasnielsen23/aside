#!/bin/sh
# usage: run_all.sh vN  -> runs+judges eng and coding sets for evals/prompt_candidates/vN.md
cd "$(dirname "$0")/.."
P=.venv/bin/python
n=$1
$P evals/run_eval.py --name $n --prompt evals/prompt_candidates/$n.md > evals/results/$n.log 2>&1
$P evals/run_eval.py --name ${n}_coding --questions evals/questions_coding.jsonl --prompt evals/prompt_candidates/$n.md > evals/results/${n}_coding.log 2>&1
$P evals/judge.py --name $n >> evals/results/$n.log 2>&1
$P evals/judge.py --name ${n}_coding --questions evals/questions_coding.jsonl >> evals/results/${n}_coding.log 2>&1
