Drafted overnight by Claude from design section 5 and the Nov 24 plan. Rewrite it in your own words if you want it to count as your brief.

# Brief: validate.py

## Goal
Check every experiment sample before any model reviews it.

## Inputs
- `root` (`str`): a folder of sample folders (or one sample folder), outside every repo.
- `timeout` (`float`): seconds allowed for each pytest run.

## Outputs
- `validate_sample(path)` returns a list of problems; an empty list means the sample is valid.
- `main` prints one line per sample and "N of M samples valid", exits 0 only when all are valid.

## Examples
1. Normal: a sample whose bug passes the visible tests and fails the hidden ones has no problems.
2. Worked out: a removed check is valid when the answer points at the line where the gap is.
3. Unusual: a bug the hidden tests miss is invalid; so is a bug that breaks the visible tests.
4. Broken: a missing answer.toml, an id that does not match the folder, or an unknown bug type is reported by name.

## Out of scope
- Never calls a model. Never writes inside a sample. Does not score reviews (scorer) or run them (runner).

## Touches
- src/botkit/experiment/validate.py (new file)
