# FAQ and Price-List Agent

## Sources

The local knowledge base contains only the project-owned sources under
`data/knowledge/`: `faq.md` and `price-list.md`. The price source explicitly
says no verified price was supplied, so a price question receives that source
passage and is routed to a human. No price is inferred.

## Retrieval and response boundary

`LocalKnowledgeIndex` splits Markdown by headings and ranks passages using
normalized token overlap. `FaqAgent` returns the matched source passage as-is;
it does not generate or expand an answer. Empty, unsupported, low-match, or
failed retrievals return no answer and a typed handoff reason. A passage can
also provide a supported answer and request a human follow-up, as the
price-list source does. The caller can persist the question, source reference,
result, and handoff through the interaction event boundary.

The retriever interface can be replaced by a LangChain-backed or vector
retriever without changing the FAQ agent contract. The current local index uses
synonym-normalized token overlap for deterministic, no-network retrieval. It
does not claim semantic embedding search.
