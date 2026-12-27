import unittest

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import Field

from shramii_voice_agent.llm.detail_extractor import LangChainDetailExtractor


class _FakeChatModel(BaseChatModel):
    prompts: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fake-structured-model"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="unused"))])

    def with_structured_output(self, schema, **kwargs):
        def respond(prompt_value):
            self.prompts.append(prompt_value.to_messages()[-1].content)
            return {
                "language": "en",
                "appliance_problem": "washing machine is leaking",
                "address_landmark": "near Lotus Park",
                "preferred_slot_code": "morning-1",
                "confidence": 0.93,
                "uncertain_fields": [],
            }

        return RunnableLambda(respond)


class LangChainDetailExtractorTests(unittest.TestCase):
    def test_fake_chat_model_runs_prompt_and_validates_structured_output(self):
        model = _FakeChatModel()
        extractor = LangChainDetailExtractor(model)

        result = extractor.extract("Washer leak near Lotus Park, morning-1")

        self.assertEqual(result.appliance_problem, "washing machine is leaking")
        self.assertEqual(result.preferred_slot_code, "morning-1")
        self.assertIn("Washer leak near Lotus Park", model.prompts[0])

    def test_rejects_empty_or_oversized_transcript_before_model_call(self):
        model = _FakeChatModel()
        extractor = LangChainDetailExtractor(model)

        with self.assertRaisesRegex(ValueError, "non-empty"):
            extractor.extract(" ")
        with self.assertRaisesRegex(ValueError, "5,000"):
            extractor.extract("x" * 5001)
        self.assertEqual(model.prompts, [])
