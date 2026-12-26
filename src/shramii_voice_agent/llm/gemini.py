"""Gemini chat-model construction kept outside agent and prompt logic."""

from langchain_google_genai import ChatGoogleGenerativeAI

from shramii_voice_agent.llm.config import GeminiModelConfig
from shramii_voice_agent.llm.detail_extractor import LangChainDetailExtractor


def create_gemini_detail_extractor(
    config: GeminiModelConfig,
) -> LangChainDetailExtractor:
    """Build the optional Gemini adapter with bounded request retries."""
    model = ChatGoogleGenerativeAI(
        model=config.model_name,
        api_key=config.api_key,
        timeout=30,
        max_retries=1,
    )
    return LangChainDetailExtractor(model)
