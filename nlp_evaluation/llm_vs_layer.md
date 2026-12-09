# Final test set: language model alone vs. deterministic layer

| Field | n | LLM alone | After layer | Corrected | Introduced | exact McNemar p |
|---|---|---|---|---|---|---|
| Metric (all) | 450 | 372 (82.7 %) | 442 (98.2 %) | 78 | 8 | 1.5e-15 |
| Target / entity (all) | 450 | 318 (70.7 %) | 439 (97.6 %) | 128 | 7 | 6.7e-30 |
| Time filter (all) | 450 | 247 (54.9 %) | 435 (96.7 %) | 198 | 10 | 1.7e-46 |
| Time filter (with_time_reference) | 396 | 221 (55.8 %) | 383 (96.7 %) | 172 | 10 | 3.0e-39 |

Parse failures: 0. Questions refused or demoted by the layer: 119.
Interventions (number of questions): {'source_reset': 331, 'metric_demoted_to_general_chat': 80, 'target_filtered': 50, 'filter_set_unsupported': 18, 'filter_set_future': 9, 'invalid_target_rejected': 12}

The language model does not output the data source; the source is always set by the deterministic layer ('source_reset'), so the source and the complete intent are not compared for the model alone.
