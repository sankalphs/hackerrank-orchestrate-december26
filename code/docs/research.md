# Phase 3 web research (2026-12-12)

Sources are mostly secondary (aggregators, blogs, arXiv listings that could not all be verified).

## Decision models: TypeSafe JEV
- JEV is a "System 1" decision model: it maps state to a typed choice with probabilities in one forward pass. It does not write text. ([arXiv 2610.02267](https://arxiv.org/pdf/2610.02267))
- Proposed role: fast router inside agent harnesses (which model, whether to call a tool, escalate, cache).
- Limits: "What Can't Jev Decide?" finds it decides what one record says, not what several records imply together. ([arXiv 2610.24929](https://arxiv.org/pdf/2610.24929))
- "When Jev Helps and Hurts": delegating a decision helps one host model and hurts another; the gain depends on which decision point is delegated. ([arXiv 2611.39088](https://arxiv.org/pdf/2611.39088))
- Price ~$0.042 per M input tokens, output free; access via TypeSafe waitlist, Vercel AI Gateway or Cloudflare Workers AI. ([eesel](https://www.eesel.ai/blog/typesafe-jev-pricing), [aimlapi docs](https://docs.aimlapi.com/api-references/decision-models/typesafe/jev))
- Fit for us: our decisions need several records together (outcome + secondary + limit + cap + cutoff), which is the documented weak spot. Plausible narrow use: an escalation router (accept vs re-run with another model). Tested 2026-12-12 with a TypeSafe key (`POST https://api.typesafe.ai/v1/systemone`, model `jev-latest` = jev-1.14.0): as decider 0.838 per-scope accuracy vs greedy 1.000; as router AUROC 0.751 (see phase4_results.md).

## ScaleDown CDM (constrained decoding models)
- Small task-specific models for classify, extract, summarize, decisions and compress; launched 2026-10-13; free through December 2026. ([aiposthub](https://www.aiposthub.com/scaledown-cdm-specialized-agent-tasks/), [Plain English test](https://ai.plainenglish.io/scaledown-cdms-fast-cheap-classify-extract-and-summarize-models-tested-a347075a8429))
- API: `https://api.scaledown.xyz`, `x-api-key` header; LiteLLM routes classify/extract/decisions/compress. ([LiteLLM docs](https://docs.litellm.ai/docs/providers/scaledown))
- Fit for us: `compress` could shrink tool results (token efficiency); `extract` could pull rule parameters (block prices, per-arm minimums, reporting lags) out of limit reasons and questions. Tested 2026-12-12 (compress only; `POST /compress/raw/`, response under `results`): rate "auto" leaves JSON tool output unchanged; fixed rate 0.6 truncates and drops most numbers and IDs. Extract/classify native request bodies are undocumented (OpenAPI spec 404), so not tested.

## Available models
- subq-savant-1.4: $0.10 / $0.50 per M tokens, cached input $0.01, 4M-token context. ([OpenCode data](https://opencode.ai/data/subquadratic/subq-savant-1-4.md), [letsdatascience](https://letsdatascience.com/news/subquadratic-releases-subq-savant-with-4-million-token-conte-706c4738))
- meta/muse-ember-1.1: $0.07 / $0.35 per M tokens, 1M context, text/image/audio/video/PDF input. ([cryptobriefing](https://cryptobriefing.com/meta-muse-ember-1-1-pricing-business-tasks/), [letsdatascience](https://letsdatascience.com/news/meta-releases-muse-ember-11-with-30-lower-token-prices-3861be25))
- deepseek-v4.1-flash (1017 checkpoint): tool calling and image input supported; no checkpoint-specific benchmarks found. ([vLLM recipe](https://recipes.vllm.ai/deepseek-ai/DeepSeek-V4.1-Flash), [Merge](https://docs.merge.dev/merge-gateway/models/details/deepseek-deepseek-v4-1-flash))
- Measured here: all three do OpenAI-style function calling; all read images; only muse-ember read our mp4 files (native video with audio, timestamps matched the segment table).

## Verifier and retry loops
- Verifier feedback and structured retries show gains, mostly in controlled studies: self-healing orchestrator 98.8% vs 94.5% retry-only ([alphaxiv 2606.01416](https://www.alphaxiv.org/abs/2606.01416)); pre-execution checks such as IBM SPARC ([arXiv 2603.15473](https://arxiv.org/html/2603.15473v1)); structured reflection for tool calls ([arXiv 2509.18847](https://arxiv.org/html/2509.18847v2)).
- Design takeaway used here: the verifier returns specific, record-cited violations; the agent revises; warnings are "fix or justify", not silent repairs.
