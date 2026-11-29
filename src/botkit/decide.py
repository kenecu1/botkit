def decide(problems: tuple[str, ...], error: str | None, passed: bool | None) -> tuple[str,str | None]:
    """Pick one outcome for a run: VIOLATION, then ERROR, then FAIL, then PASS."""
    if problems:
        return ("VIOLATION","; ".join(problems))
    if error:
        return ("ERROR", error)
    if not passed:
        return ("FAIL", "tests did not run" if passed is None else "tests failed")
    return ("PASS", None)
    
    