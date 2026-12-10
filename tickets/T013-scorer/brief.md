# Brief: scorer

## Goal
The scorer looks at each review and grades it based on a frozen ruleset made prior. Only catches severity bugs, ignores the rest. Makes sure it 
is on the same file and looking at the estimated lines (within 5). Contains attempt if a error or crash occurs for a review, the only attempt that counts
is the latest attempt per row that isn't thrown out.

## Inputs
This function takes in the reviwers output via result.jsonl, where the bug is located via answer.toml, looks at thrown_out.jsonl to see which reviews
it should skip.

## Outputs
Writes scored.jsonl, which contains a grade for each review per line.
Bug: caught, loose_caught, other_bug_findings; clean: those null, plus false_alarm and judge_minutes null for me.

## Examples
1. Normal: bug finding in record.py at 113 to 114 → caught True, loose_caught True, other_bug_findings 0
2. Worked out: bug finding in record.py at 125 → caught False, loose_caught True, other_bug_findings 1
3. Unusual: only a risk finding in record.py at 117 → caught False, loose_caught False, other_bug_findings 0
4. Clean version: any review → caught null, loose_caught null, other_bug_findings null

## Out of scope
Analyze runs so a review must be caught in atleast 2 of 3 runs.
I judge whether a false alarm is valid or not.

## Touches
- src/botkit/experiment/scorer.py
- tests/test_scorer.py