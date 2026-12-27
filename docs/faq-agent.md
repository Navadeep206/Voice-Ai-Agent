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
uses `HybridKnowledgeIndex`: Gemini document/query embeddings index the chunks
in LangChain's `InMemoryVectorStore`, semantic similarity retrieves the top
passages, and lexical overlap helps disambiguate the small source collection.
The vector index is built once per process and reused; embedding failures fall
back to the deterministic local index.

After a supported passage clears the retrieval threshold, the optional Gemini
FAQ synthesizer uses a LangChain prompt and Pydantic structured output to phrase
a concise answer from that passage only. The prompt treats the question as
untrusted data. The source passage, source title, and handoff decision remain
attached to the result. Passages that require a human follow-up stay verbatim so
the model cannot weaken their price or policy caveats. If generation fails or
returns invalid output for an ordinary FAQ, the retrieved source text is used.
Empty, unsupported, low-match, or failed retrievals return no answer and a
typed handoff reason. The caller can persist the question, source reference,
result, and handoff through the interaction event boundary.

The FAQ agent depends on the `KnowledgeRetriever` protocol and an optional
`FaqAnswerSynthesizer` protocol, so either stage can be replaced without
changing FAQ safety policy. Without a Gemini key, both stages stay local and
deterministic, returning source passages as answers. With Gemini configured,
the source passages are sent to the embedding API and a retrieved passage plus
the synthetic customer question are sent to the chat model; use synthetic
questions in this demo.
