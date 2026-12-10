from botkit.experiment.scorer import score_review


ANSWER = {"file": "src/botkit/record.py", "line_start": 117, "line_end": 117}


def make_row(version, findings):
    return {
        "review_id": "r_test",
        "row_id": f"S01-{version}-codex-1",
        "sample_id": "S01",
        "version": version,
        "reviewer": "codex",
        "run": 1,
        "review": {"summary": "test", "findings": findings},
    }


def finding(line_start, line_end, severity="bug", file="src/botkit/record.py"):
    return {"file": file, "line_start": line_start, "line_end": line_end, "severity": severity}


def test_bug_finding_113_to_114():
    row = make_row("bug", [finding(113, 114)])

    result = score_review(row, ANSWER)

    assert result["caught"] is True
    assert result["loose_caught"] is True
    assert result["other_bug_findings"] == 0


def test_bug_finding_125():
    row = make_row("bug", [finding(125, 125)])
    
    result = score_review(row, ANSWER)

    assert result["caught"] is False
    assert result["loose_caught"] is True
    assert result["other_bug_findings"] == 1


def test_risk_finding_in_117():
    row = make_row("bug", [finding(117, 117, severity="risk")])
    
    result = score_review(row, ANSWER)

    assert result["caught"] is False
    assert result["loose_caught"] is False
    assert result["other_bug_findings"] == 0    


def test_clean_version():
    row = make_row("clean", [finding(117, 117)])
    
    result = score_review(row, ANSWER)

    assert result["caught"] is None
    assert result["loose_caught"] is None
    assert result["other_bug_findings"] is None
    
