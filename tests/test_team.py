from mindspace.agents.runtime import Mind, _norm
from mindspace.agents.team import SUGGESTED, Team
from mindspace.llm import Message, ToolCall


def test_find_by_spoken_spelling():
    team = Team(SUGGESTED)
    assert team.find("Jarviz").name == "Jarvys"      # as speech to text might spell it
    assert team.find("edith").name == "Edyth"
    assert team.find("Friday").name == "Fryday"
    assert team.find("Vision").name == "Vizion"
    assert team.find("nobody") is None
    assert team.lead.name == "Vizion"


def test_norm_for_voice_commands():
    assert _norm("Yes!") == "yes"
    assert _norm("Don't do it.") == "dont do it"
    assert _norm("  STOP  everything ") == "stop everything"


def test_repair_answers_dangling_tool_calls():
    m = Mind()
    m.history = [Message("user", "hi"),
                 Message("assistant", "", tool_calls=[ToolCall("a", "delegate", {}), ToolCall("b", "list_tasks", {})]),
                 Message("tool", "Task #1 started", tool_call_id="a")]
    m._repair()
    assert [x.tool_call_id for x in m.history if x.role == "tool"] == ["a", "b"]


def test_trim_starts_with_user():
    m = Mind()
    m.history = [Message("user" if i % 3 == 0 else "assistant", str(i)) for i in range(90)]
    m._trim()
    assert m.history[0].role == "user" and len(m.history) <= 45


def test_lead_addresses_you_by_your_chosen_title():
    from mindspace.agents.prompts import lead_prompt, specialist_prompt
    team = Team.load()
    sir = lead_prompt(team, address="Sir")
    assert 'Address the user as "Sir"' in sir and "Shall I have Jarvys save it, Sir?" in sir
    plain = lead_prompt(team, address="")
    assert "Sir" not in plain and "Shall I have Jarvys save it?" in plain
    assert "Pass on a teammate's doubts" in plain
    assert 'call them "Sir"' in specialist_prompt(team.specialists[0], team, address="Sir")
    assert "call them" not in specialist_prompt(team.specialists[0], team, address="")


def test_a_natural_yes_or_no_answers_the_question_and_nothing_else_does():
    from mindspace.agents.runtime import yes_or_no
    for said in ["Yes", "Yes, go ahead.", "Yes please!", "OK, do it", "Sure, go ahead, thank you", "Yeah, that's fine", "Of course, please do"]:
        assert yes_or_no(said) is True, said
    for said in ["No", "No thanks.", "No, don't do it", "Don't do that", "Do not do it", "Stop", "No, stop please"]:
        assert yes_or_no(said) is False, said
    for said in ["Yes, but keep the PDF", "Yes and delete the rest too", "Sure? What is it?", "No, yes", "Yes, no", "OK stop", "Not sure", "Thank you", "",
                 "Please don't go ahead", "Yesterday", "Do it later", "Go ahead and tell me first"]:
        assert yes_or_no(said) is None, said
