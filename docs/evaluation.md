# Evaluation

`python -m evals.run` measures HYB AI through its own code on a fixed data set: six short documents in English and Turkish, 20 questions with a known passage, 3 questions without an answer, and 2 agent tasks (`backend/evals/data`).

```sh
cd backend
export HYB_ENV=test HYB_DATABASE_URL=postgresql+asyncpg://hyb:hyb@localhost:5432/hyb_test HYB_DATA_DIR=/tmp/hyb-eval
python -m evals.run                                                    # retrieval only, free
python -m evals.run --kind openai --model MODEL --embedding-model MODEL \
    --key-env OPENAI_API_KEY --out evals/results/NAME.json             # makes paid requests
```

It empties the database and refuses any whose name does not end in `_test` or `_e2e`. Each report records the version, provider, models, data set version and time.

| Measure | Meaning |
| --- | --- |
| recall@k, MRR | Is the right passage among the first k results, and how high? |
| contains_expected_fact | Does the answer contain the known fact? |
| cites_right_passage | Does a citation point to the right passage? |
| answers_with_invented_citations | How often did the model cite a number that does not exist, before HYB AI removed it? |
| unanswerable_without_citation | Rough sign that the model admits what the files do not say. Read the texts too. |
| facts_found, tool_success_rate | Did a task find the required facts, and did its tools work? |

## Result for 0.1.0

Keyword search without any model, 29 December 2026 ([report](../backend/evals/results/retrieval-keyword-0.1.0.json)):

| Questions | Number | recall@1 | recall@5 | MRR@10 |
| --- | --- | --- | --- | --- |
| All | 20 | 0.65 | 0.90 | 0.76 |
| Direct wording | 9 | 0.67 | 1.00 | 0.82 |
| Rephrased | 7 | 0.43 | 0.71 | 0.56 |
| Turkish | 4 | 1.00 | 1.00 | 1.00 |

Rephrased questions show why an embedding model helps. **No result with a real embedding or chat model exists yet.** CI fails if keyword recall@5 falls below 0.85.

## Limits

The set is small and was written together with the software, so it finds regressions but does not predict quality on your files. One question more or less moves the total by five points. Checking for a fact as text misses correct answers in other words and accepts wrong sentences that contain the right number. Automated checks do not replace reading answers.

`python -m evals.load` measures response times under load. See [Status and limits](status.md#performance-limits).
