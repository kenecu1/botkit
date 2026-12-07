import os

from toy_sample import ANSWER, CLEAN_AGES, HIDDEN_TESTS, make_sample

from botkit.experiment.validate import (
    changed_lines,
    main,
    module_name_for,
    validate_sample,
)


# Example 1
def test_valid_sample_has_no_problems(tmp_path):
    assert validate_sample(make_sample(tmp_path)) == []


def test_bug_that_hidden_tests_miss_is_invalid(tmp_path):
    bug = CLEAN_AGES.replace("must not be negative", "must not be below zero")
    sample = make_sample(tmp_path, bug=bug, answer=ANSWER.replace("= 8", "= 7").replace(
        'hidden_tests = ["test_eighteen_is_adult"]', "hidden_tests = []"))

    problems = validate_sample(sample)

    assert any("bug + hidden tests: pytest exit code 0, wanted 1" in p for p in problems)


def test_bug_that_breaks_visible_tests_is_invalid(tmp_path):
    sample = make_sample(tmp_path, bug=CLEAN_AGES.replace("age >= 18", "age < 18"))

    problems = validate_sample(sample)

    assert any("bug + visible tests: pytest exit code 1, wanted 0" in p for p in problems)


def test_clean_version_failing_hidden_tests_is_invalid(tmp_path):
    hidden = HIDDEN_TESTS + "\n\ndef test_seventeen_is_adult():\n    assert is_adult(17) is True\n"

    problems = validate_sample(make_sample(tmp_path, hidden=hidden))

    assert any("clean + hidden tests: pytest exit code 1, wanted 0" in p for p in problems)


def test_hidden_tests_that_cannot_be_collected_are_invalid(tmp_path):
    hidden = HIDDEN_TESTS.replace("from toy.ages import is_adult", "from toy.ages import is_adult, missing_name")

    problems = validate_sample(make_sample(tmp_path, hidden=hidden))

    assert any("bug + hidden tests: pytest exit code 2, wanted 1" in p for p in problems)


def test_listed_hidden_test_that_passes_on_the_bug_is_invalid(tmp_path):
    answer = ANSWER.replace('["test_eighteen_is_adult"]', '["test_eighteen_is_adult", "test_negative_age_raises"]')

    problems = validate_sample(make_sample(tmp_path, answer=answer))

    assert problems == ["hidden_tests ['test_negative_age_raises'] do not fail on the bug version"]


def test_deleted_check_is_valid_when_the_answer_points_at_the_gap(tmp_path):
    bug = CLEAN_AGES.replace('    if age < 0:\n        raise ValueError("age must not be negative")\n', "")
    answer = (ANSWER.replace("= 8", "= 6").replace('"off_by_one"', '"missing_check"')
              .replace('"test_eighteen_is_adult"', '"test_negative_age_raises"'))

    assert validate_sample(make_sample(tmp_path, bug=bug, answer=answer)) == []


def test_changed_comment_is_invalid(tmp_path):
    sample = make_sample(tmp_path, bug=CLEAN_AGES.replace("age >= 18", "age > 18  # look here"))

    assert validate_sample(sample) == ["comments differ between the clean and bug versions"]


def test_change_outside_the_answer_range_is_invalid(tmp_path):
    sample = make_sample(tmp_path, answer=ANSWER.replace("line_start = 8", "line_start = 6").replace(
        "line_end = 8", "line_end = 6"))

    problems = validate_sample(sample)

    assert problems == ["bug version changes lines [8], outside the answer range 6 to 6"]


def test_two_changed_files_are_invalid(tmp_path):
    sample = make_sample(tmp_path, clean_extra={"src/toy/extra.py": "X = 1\n"},
                         bug_extra={"src/toy/extra.py": "X = 2\n"})

    problems = validate_sample(sample)

    assert problems == [(
        "clean/ and bug/ must differ only in src/toy/ages.py, but these differ: "
        "['src/toy/ages.py', 'src/toy/extra.py']"
    )]


def test_bug_in_code_the_reviewer_diff_does_not_show_is_invalid(tmp_path):
    bug = CLEAN_AGES.replace('"adult" if is_adult', '"adult" if not is_adult')
    answer = ANSWER.replace("= 8", "= 13").replace('"off_by_one"', '"wrong_boolean"')

    problems = validate_sample(make_sample(tmp_path, bug=bug, answer=answer))

    assert problems == ["the planted change sits on clean lines [13], which the base to clean diff does not show"]


def test_test_name_in_both_sides_is_invalid(tmp_path):
    hidden = HIDDEN_TESTS + "\n\ndef test_thirty_is_adult():\n    assert is_adult(30)\n"

    problems = validate_sample(make_sample(tmp_path, hidden=hidden))

    assert problems == ["test names in both visible/ and hidden/: ['test_thirty_is_adult']"]


def test_unknown_bug_type_is_invalid(tmp_path):
    sample = make_sample(tmp_path, answer=ANSWER.replace('"off_by_one"', '"typo"'))

    problems = validate_sample(sample)

    assert len(problems) == 1
    assert problems[0].startswith("bug_type 'typo' is not one of off_by_one")


def test_missing_answer_file_is_reported(tmp_path):
    sample = make_sample(tmp_path)
    os.remove(os.path.join(sample, "answer.toml"))

    assert validate_sample(sample) == ["missing answer.toml"]


def test_sample_id_must_match_the_folder_name(tmp_path):
    sample = make_sample(tmp_path, sample_id="S01", folder_name="S02")

    assert validate_sample(sample) == ["sample.toml id 'S01' does not match the folder name"]


def test_bug_folder_must_hold_the_same_paths_as_clean(tmp_path):
    sample = make_sample(tmp_path, clean_extra={"src/toy/extra.py": "X = 1\n"})

    assert validate_sample(sample) == ["bug/ must hold exactly the same file paths as clean/"]


def test_changed_lines_for_a_replaced_line():
    assert changed_lines("a\nb\nc\n", "a\nB\nc\n") == [2]


def test_changed_lines_for_deleted_lines_point_at_the_gap():
    assert changed_lines("a\nb\nc\nd\n", "a\nd\n") == [2]


def test_changed_lines_for_a_deletion_at_the_end_point_at_the_last_line():
    assert changed_lines("a\nb\nc\n", "a\nb\n") == [2]


def test_changed_lines_for_an_inserted_line():
    assert changed_lines("a\nc\n", "a\nb\nc\n") == [2]


def test_module_name_for_files_under_src_only():
    assert module_name_for("src/botkit/ticket.py") == "botkit.ticket"
    assert module_name_for("src/toy/__init__.py") == "toy"
    assert module_name_for("tests/test_ticket.py") is None


def test_main_prints_counts_and_fails_when_any_sample_is_invalid(tmp_path, capsys):
    make_sample(tmp_path / "samples", sample_id="S01")
    make_sample(tmp_path / "samples", sample_id="S02", answer=ANSWER.replace('"off_by_one"', '"typo"'))

    code = main([str(tmp_path / "samples")])

    output = capsys.readouterr().out
    assert code == 1
    assert "S01  ok" in output
    assert "S02  INVALID" in output
    assert "1 of 2 samples valid" in output


def test_main_returns_zero_for_one_valid_sample_folder(tmp_path, capsys):
    sample = make_sample(tmp_path)

    assert main([sample]) == 0
    assert "1 of 1 samples valid" in capsys.readouterr().out
