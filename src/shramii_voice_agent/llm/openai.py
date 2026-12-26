"""OpenAI chat-model construction kept outside agent and prompt logic."""

from langchain_openai import ChatOpenAI

from shramii_voice_agent.llm.config import OpenAIModelConfig
from shramii_voice_agent.llm.detail_extractor import LangChainDetailExtractor


def create_openai_detail_extractor(
    config: OpenAIModelConfig,
) -> LangChainDetailExtractor:
    """Build the optional provider adapter with bounded request retries."""
    model = ChatOpenAI(
        model=config.model_name,
        api_key=config.api_key,
        timeout=30,
        max_retries=1,
    )
    return LangChainDetailExtractor(model)
