# FAQ and Price-List Agent

## Sources

The local knowledge base contains only the project-owned sources under
`data/knowledge/`: `faq.md` and `price-list.md`. The price source contains
clearly labeled fictional sample ranges for retrieval demonstration. A price
question receives that passage and is routed to a human for a verified quote;
the sample values are never presented as actual customer pricing.

## Retrieval and response boundary

`LocalKnowledgeIndex` splits Markdown by headings and ranks passages using
synonym-normalized token overlap. When `GEMINI_API_KEY` is configured, the CLI
uses `HybridKnowledgeIndex`: Gemini document/query embeddings provide semantic
ranking, lexical overlap helps disambiguate small source collections, and
embedding failures fall back to the local index. `FaqAgent` returns the matched
source passage as-is; it does not generate or expand an answer. Empty,
unsupported, low-match, or failed retrievals return no answer and a typed
handoff reason. A passage can also provide a supported answer and request a
human follow-up, as the price-list source does. The caller can persist the
question, source reference, result, and handoff through the interaction event
boundary.

The FAQ agent depends on the `KnowledgeRetriever` protocol, so retrieval can be
changed without altering answer policy. Without a Gemini key, retrieval stays
deterministic and local. With Gemini configured, the source passages and FAQ
question are sent to the embedding API; use synthetic questions in this demo.
