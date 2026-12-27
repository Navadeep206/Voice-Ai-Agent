from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import Field

from shramii_voice_agent.llm.faq_synthesis import LangChainFaqAnswerSynthesizer


class _FakeChatModel(BaseChatModel):
    prompts: list[str] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fake-faq-model"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="unused"))])

    def with_structured_output(self, schema, **kwargs):
        def respond(prompt_value):
            self.prompts.append("\n".join(message.content for message in prompt_value.to_messages()))
            return {"answer": "You can request a new visit time."}

        return RunnableLambda(respond)


def test_faq_synthesis_prompt_contains_question_evidence_and_handoff_policy():
    model = _FakeChatModel()
    synthesizer = LangChainFaqAnswerSynthesizer(model)

    answer = synthesizer.synthesize(
        "Can I move my appointment?",
        "A visit can be rescheduled by request.",
        requires_handoff=True,
    )

    assert answer == "You can request a new visit time."
    assert "Can I move my appointment?" in model.prompts[0]
    assert "A visit can be rescheduled by request." in model.prompts[0]
    assert "Human follow-up required: yes" in model.prompts[0]


def test_faq_synthesis_rejects_invalid_structured_output():
    class _InvalidChatModel(_FakeChatModel):
        def with_structured_output(self, schema, **kwargs):
            return RunnableLambda(lambda _: {"answer": "", "extra": "blocked"})

    synthesizer = LangChainFaqAnswerSynthesizer(_InvalidChatModel())

    try:
        synthesizer.synthesize("Question", "Passage", requires_handoff=False)
    except Exception as exc:
        assert "answer" in str(exc) or "extra" in str(exc)
    else:
        raise AssertionError("invalid model output must fail Pydantic validation")
