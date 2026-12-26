# LangChain Detail Extraction

## Adapter flow

`OpenAIModelConfig` reads `SHRAMII_OPENAI_MODEL` and `OPENAI_API_KEY` only when
the optional provider adapter is constructed. `create_openai_detail_extractor`
builds the provider model. `LangChainDetailExtractor` combines a task prompt
with the model's Pydantic structured-output method and validates the result as
`ExtractedVisitDetails`. The existing `DetailAgent` then applies uncertainty,
confidence, and urgent-case routing.

The prompt treats the transcript as data, requires exact stated slot codes,
represents missing/ambiguous fields as uncertain, and forbids invented details.
Provider and schema errors bubble to `DetailAgent`, which returns a typed
technical handoff. The provider adapter uses one bounded retry and a 30-second
timeout.

## Configuration and cost

Copy `.env.example` to a local `.env`, fill the two values, then export them
from the shell (or export them directly). `.env` is ignored by Git. The project
does not load `.env` automatically; configuration is explicit through
`OpenAIModelConfig.from_environment()`.

```bash
set -a
source .env
set +a
```

The LangChain/OpenAI adapter is optional. Calling this adapter sends transcript
text to the configured model provider and may incur provider usage charges.

## Use

```python
from shramii_voice_agent.agents.details import DetailAgent
from shramii_voice_agent.llm.config import OpenAIModelConfig
from shramii_voice_agent.llm.openai import create_openai_detail_extractor

extractor = create_openai_detail_extractor(OpenAIModelConfig.from_environment())
agent = DetailAgent(extractor)
result = agent.process("The washing machine is leaking. I am near City Market. Slot M2 works.")
```
