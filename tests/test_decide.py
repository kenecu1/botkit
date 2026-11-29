import pytest
from botkit.decide import decide 

@pytest.mark.parametrize("problems, error, passed, expected", [
    ((),              None,      True,  "PASS"),
    ((),              None,      False, "FAIL"),
    ((),              "timeout", None,  "ERROR"),
    (("HEAD moved",), None,      True,  "VIOLATION"),
    (("HEAD moved",), "timeout", None,  "VIOLATION"),
    (("HEAD moved",), None,      False, "VIOLATION"),
    ((),              "timeout", False, "ERROR"),
    (("HEAD moved",), "timeout", False, "VIOLATION"),
    ((),              None,      None,  "FAIL"),
])
def test_decide_order(problems, error, passed, expected):
    outcome, reason = decide(problems, error, passed)
    assert outcome == expected