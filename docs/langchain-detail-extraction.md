# LangChain Detail Extraction

## Adapter flow

`GeminiModelConfig` reads `SHRAMII_GEMINI_MODEL` and `GEMINI_API_KEY` only when
the optional provider adapter is constructed. `create_gemini_detail_extractor`
builds the Gemini chat model. `LangChainDetailExtractor` combines the task
prompt with the model's Pydantic structured-output method and validates the
result as `ExtractedVisitDetails`. The existing `DetailAgent` then applies
uncertainty, confidence, and urgent-case routing.

The prompt treats the transcript as data, requires exact stated slot codes,
represents missing or ambiguous fields as uncertain, and forbids invented
details. Provider and schema errors bubble to `DetailAgent`, which returns a
typed technical handoff. The provider adapter uses one bounded retry and a
30-second timeout.

## Configuration

Get a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).
Set `GEMINI_API_KEY` and `SHRAMII_GEMINI_MODEL` in the local `.env` file. The
checked-in `.env.example` uses `gemini-2.5-flash` as the example model. The
project does not load `.env` automatically; export it before running commands:

```bash
set -a
source .env
set +a
```

## Use

```python
from shramii_voice_agent.agents.details import DetailAgent
from shramii_voice_agent.llm.config import GeminiModelConfig
from shramii_voice_agent.llm.gemini import create_gemini_detail_extractor

extractor = create_gemini_detail_extractor(GeminiModelConfig.from_environment())
agent = DetailAgent(extractor)
result = agent.process("The washing machine is leaking. I am near City Market. Slot M2 works.")
```

The optional adapter sends transcript text to Google Gemini and may incur
provider usage charges. Keep API keys in the ignored local `.env` file and do
not include real customer information in LangSmith traces.
