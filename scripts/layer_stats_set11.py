"""Language model alone vs. deterministic layer on test set 11 (Table 6 of publication 2).

Input: nlp_eval/results_set11.json = intent run of the frozen system on set 11 (run_nlp_eval.py, SMARTAI_TODAY=2026-10-07),
       which stores for every question the raw output of the language model ("raw") and the final output ("final"),
       both scored field by field against the ground truth. Its final scores are identical to the intent scores in
       nlp_evaluation/results.json (checked below).
Output: llm_vs_layer.json, llm_vs_layer.md
"""
import json
import os
from collections import Counter
from math import comb

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "publication 2", "tests", "v6_analysis")


def mcnemar_exact(b, c):
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def main():
    recs = json.load(open(os.path.join(HERE, "results_set11.json"), encoding="utf-8"))["records"]
    v6 = {r["id"]: r for r in json.load(open(os.path.join(os.path.dirname(HERE), "publication 2", "tests", "v6", "results.json"),
                                             encoding="utf-8"))["rows"]}
    assert len(recs) == 450 and all(r["final_score"]["intent"] == v6[r["id"]]["intent_correct"] for r in recs)
    res = {"n_questions": len(recs), "parse_failures": sum(r["parse_fail"] for r in recs), "fields": {}}
    for field, label in [("metric", "Metric"), ("target", "Target / entity"), ("filter", "Time filter")]:
        for scope, rows in [("all", recs), ("with_time_reference", [r for r in recs if r["final_score"].get("time_scored")])]:
            if field != "filter" and scope != "all":
                continue
            raw = sum(r["raw_score"][field] for r in rows)
            fin = sum(r["final_score"][field] for r in rows)
            b = sum((not r["raw_score"][field]) and r["final_score"][field] for r in rows)
            c = sum(r["raw_score"][field] and not r["final_score"][field] for r in rows)
            res["fields"][f"{field}/{scope}"] = {"label": label, "n": len(rows), "llm_alone": raw, "after_layer": fin,
                                                 "corrected": b, "introduced": c, "mcnemar_exact_p": mcnemar_exact(b, c)}
    inter = Counter(k for r in recs for k in r["interventions"])
    res["interventions_questions"] = dict(inter)
    res["refused_or_demoted"] = sum(any(k in r["interventions"] for k in
                                        ("metric_demoted_to_general_chat", "invalid_target_rejected", "filter_set_unsupported",
                                         "filter_set_future")) for r in recs)
    res["note"] = ("The language model does not output the data source; the source is always set by the deterministic layer "
                   "('source_reset'), so the source and the complete intent are not compared for the model alone.")
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, "layer.json"), "w", encoding="utf-8"), indent=1)
    md = ["# Final test set: language model alone vs. deterministic layer", "",
          "| Field | n | LLM alone | After layer | Corrected | Introduced | exact McNemar p |", "|---|---|---|---|---|---|---|"]
    for k, v in res["fields"].items():
        md.append(f"| {v['label']} ({k.split('/')[1]}) | {v['n']} | {v['llm_alone']} ({100 * v['llm_alone'] / v['n']:.1f} %) | "
                  f"{v['after_layer']} ({100 * v['after_layer'] / v['n']:.1f} %) | {v['corrected']} | {v['introduced']} | {v['mcnemar_exact_p']:.1e} |")
    md += ["", f"Parse failures: {res['parse_failures']}. Questions refused or demoted by the layer: {res['refused_or_demoted']}.",
           f"Interventions (number of questions): {res['interventions_questions']}", "", res["note"]]
    open(os.path.join(OUT, "layer.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
