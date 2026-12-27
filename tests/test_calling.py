import unittest
from uuid import UUID

from shramii_voice_agent.agents.calling import CallingAgent, CallingNextStep
from shramii_voice_agent.domain.enums import CallOutcome, HandoffReason


def _caller() -> CallingAgent:
    return CallingAgent(
        interaction_id=UUID("90000000-0000-4000-8000-000000000001"),
        customer_id=UUID("10000000-0000-4000-8000-000000000001"),
    )


class CallingAgentTests(unittest.TestCase):
    def test_invalid_menu_is_bounded_and_handed_off(self) -> None:
        caller = _caller()
        self.assertEqual(caller.handle_menu_response("7").next_step, CallingNextStep.RETRY_MENU)
        result = caller.handle_menu_response("7")
        self.assertEqual(result.handoff_reason, HandoffReason.REPEATED_INVALID_INPUT)

    def test_no_answer_has_no_transcript_or_confirmation(self) -> None:
        result = _caller().handle_menu_response(None)
        self.assertEqual(result.response.outcome, CallOutcome.NO_ANSWER)
        self.assertIsNone(result.transcript_text)

    def test_follow_up_correction_overrides_confirmation(self) -> None:
        caller = _caller()
        caller.handle_menu_response("1")
        result = caller.handle_follow_up_text("Actually, I will not be home.")
        self.assertEqual(result.response.outcome, CallOutcome.RESCHEDULE_REQUESTED)

    def test_hindi_follow_up_correction_requests_reschedule(self) -> None:
        caller = _caller()
        caller.handle_menu_response("1")
        result = caller.handle_follow_up_text("मैं घर पर नहीं रहूँगा")
        self.assertEqual(result.response.outcome, CallOutcome.RESCHEDULE_REQUESTED)

    def test_cancel_negation_does_not_cancel_visit(self) -> None:
        caller = _caller()
        caller.handle_menu_response("1")

        result = caller.handle_follow_up_text("I am not going to cancel my visit")

        self.assertEqual(result.response.outcome, CallOutcome.CONFIRMED)

    def test_inflected_cancel_request_is_recognized(self) -> None:
        caller = _caller()
        caller.handle_menu_response("1")

        result = caller.handle_follow_up_text("Please cancel my visit")

        self.assertEqual(result.response.outcome, CallOutcome.CANCELLED)

    def test_reschedule_negation_does_not_reschedule_visit(self) -> None:
        caller = _caller()
        caller.handle_menu_response("1")

        result = caller.handle_follow_up_text("I am not planning to reschedule")

        self.assertEqual(result.response.outcome, CallOutcome.CONFIRMED)

    def test_stop_contact_sets_suppression(self) -> None:
        caller = _caller()
        result = caller.handle_menu_response("Do not call me again")
        self.assertEqual(result.response.outcome, CallOutcome.DO_NOT_CALL)
        self.assertTrue(result.suppress_future_calls)
        with self.assertRaisesRegex(RuntimeError, "calling interaction is ended"):
            caller.handle_menu_response("1")

    def test_blank_follow_up_handoff_ends_interaction(self) -> None:
        caller = _caller()
        caller.handle_menu_response("1")

        result = caller.handle_follow_up_text("   ")

        self.assertEqual(result.next_step, CallingNextStep.HUMAN_HANDOFF)
        with self.assertRaisesRegex(RuntimeError, "calling interaction is ended"):
            caller.handle_follow_up_text("I am home now")
