# Token usage and cost

Run: final full-dataset run that produced `output.csv` (500 requests): every model call made in this run, including retries, verifier revisions, live creative inspection and the evaluator judge (one pass). Media cards built before this run are listed separately below.

Price basis: deepseek/deepseek-v4.1-flash-1017-free: $0.0/M in, $0.0/M out; subq-savant-1.4: $0.1/M in, $0.5/M out; meta/muse-ember-1.1: $0.07/M in, $0.35/M out. ZenMux returns the billed cost per call and that value is used directly. The TokenRouter DeepSeek model is the free tier ($0).
Claude models: not used. The Anthropic key had no credit during the challenge.

| provider | model | purpose | calls | input tokens | output tokens | reasoning tokens (in output) | cached input | est. cost USD |
|---|---|---|---|---|---|---|---|---|
| SubQ | subq-savant-1.4 | judge | 509 | 5,140,396 | 712,586 | 696,589 | 653,824 | 0.8115 |
| ZenMux | meta/muse-ember-1.1 | agent | 3066 | 23,393,309 | 4,610,388 | 2,873,675 | 19,147,080 | 1.9492 |
| ZenMux | meta/muse-ember-1.1 | inspect_media | 85 | 94,423 | 100,621 | 74,284 | 1,744 | 0.0417 |
| **total** | | | **3660** | **28,628,128** | **5,423,595** | 3,644,548 | 19,802,648 | **2.8024** |

Per model:

| model | calls | input | output | cost USD |
|---|---|---|---|---|
| meta/muse-ember-1.1 | 3151 | 23,487,732 | 4,711,009 | 1.9909 |
| subq-savant-1.4 | 509 | 5,140,396 | 712,586 | 0.8115 |

- Total tokens: 34,051,723
- Average tokens per request: 68,103
- Estimated total cost: $2.8024
- Estimated cost per request: $0.00560
- Model calls per request: 7.3

Solution only (agent, retries, live creative inspection; evaluator judge excluded; cached cards excluded):

- Calls: 3,151; input tokens: 23,487,732; output tokens: 4,711,009
- Total tokens: 28,198,741; average per request: 56,397
- Estimated cost: $1.9909; per request: $0.00398

## One-time cached media cards (built before this run, reused, not rebuilt)

One description card per image or video, read by `inspect_creative` and the judge pack. They were built once before this run (ledgers: `runs/ledger_media.jsonl`, `runs/cards_gallery/ledger.jsonl`) and are not part of the totals above.

| provider | model | purpose | calls | input tokens | output tokens | reasoning tokens (in output) | cached input | est. cost USD |
|---|---|---|---|---|---|---|---|---|
| ZenMux | meta/muse-ember-1.1 | media_card | 88 | 80,281 | 104,713 | 64,294 | 372 | 0.0422 |

- Total including the cached cards: 3,748 calls, 34,236,717 tokens, $2.8446
