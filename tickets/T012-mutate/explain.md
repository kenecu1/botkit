# T012 mutate explain

Tier: B (interface level explain)

## What it does

## Interface

## Check questions
- Why does `base/` hold the module with one function stubbed out, instead of the module before any change?
- How does the tool decide which tests become hidden tests, and why can a mutant that every test catches never become a sample?
- Why is every mutation a text splice at AST positions instead of rewriting the file with `ast.unparse`?

## Compared with the bot's summary
