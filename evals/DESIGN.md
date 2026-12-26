# Does show() help an agent answer questions?

Written on 2026-12-23, before any model has seen these questions. No real run has been made.

## Question

Given the same number of tokens per view, does an agent answer more questions correctly with `show()` than with text that is cut off? And how much accuracy, if any, does it lose against seeing everything?

## Conditions

| Name | First view | Tool |
|---|---|---|
| raw | the full text: JSON, CSV, log or traceback | none |
| cut | the start of that text, up to the budget, and a note of how much there is | none |
| cut+read | the same | `read(start, stop)`, by character, and `search(text)` |
| show | `show(obj, 500)` | none |
| show+focus | the same | `focus(path)` |

The budget is 500 tokens for every view and every tool result, by the same estimate (`estimate_tokens`). `search` finds literal text, ignores case, and returns the number of matches with the position and surroundings of each. Both conditions with tools allow at most 16 calls per question. The instructions are the same everywhere; the only differences are the view and the tools. The model isn't told how to read `show()` output beyond what the output and the tool description say.

## Data and questions

Six made-up datasets from fixed seeds: a ticket API response, a sales table, a server log, service metrics, editor settings and a chained exception. There are 36 questions in `questions.json`. Their answers were worked out from the data, never from `show()` output.

| Kind | Questions | What it tests |
|---|--:|---|
| omitted | 11 | the answer is in one place in the middle |
| whole | 6 | every record is needed, so a preview can't be enough |
| shape | 8 | counts, column names, missing keys |
| edge | 9 | the answer is near the start or the end |
| control | 2 | the data fits in the budget, so no condition should fail |

We expect `show()` without a tool to do worse than cut text on tickets-08, sales-17, log-23 and traceback-36, and to fail most "whole" questions. The field `favours` in `questions.json` holds our guess for each question.

## Scoring

By code, with no model as a judge. The answer is the last line that starts with `ANSWER:`.

- right: equal to the expected answer. Numbers are compared as numbers, lists in any order, text without regard to case or surrounding quotes.
- wrong: any other answer.
- unknown: the model said UNKNOWN.
- none: no `ANSWER:` line.

Only "right" counts towards accuracy. Wrong and unknown are reported apart, because a confident wrong answer does more harm.

## Metrics

Accuracy, wrong answers, total input tokens, total output tokens, model calls, tool calls and tool errors. Tokens are those the provider reports, with cached input counted in full.

- **Main comparison:** accuracy of show+focus minus cut+read.
- **Second:** show minus cut, and show+focus minus raw.
- Differences are paired by question, with a 95% bootstrap interval over questions.

## What we will conclude

- We say that `show()` helps only if the interval for the main comparison is entirely above zero.
- If it's entirely below zero, we say that it does worse.
- Otherwise we say that this test can't tell. With 36 questions, a difference smaller than roughly 15 points will probably end up here.
- All five conditions, all kinds and the unfavourable questions are reported, whatever they show.

## Stopping early

A run has three hard stops, all counted over restarts: 1,332 model calls, 400,000 input tokens (cached input included) and 60,000 output tokens (thinking included). Usage is watched while a question runs, and Claude Code is killed before a call that would pass a stop. A question isn't started if half as much again as the average question so far no longer fits.

Questions go in one fixed shuffled order (seed 60), each in all its conditions before the next one, so a stopped run still has complete questions. **A stopped run is reported as incomplete**: a smaller test, of the first questions in that order. Only complete questions are in its tables. The rules above still give its verdict, which then holds for the smaller test only. Where it stops depends on tokens, never on scores. With fewer than 12 questions in reach after the first, the run ends there.

## Changing anything

`FROZEN.json` holds hashes of the test, the library and the prompts, and a run refuses to start if they differ. If the test or library has to change after a real run, the old results stay, the version and the reason are noted here, and new questions are written. The library must not be tuned on these questions.

### Changes so far

- 2026-12-23, before any run: ids in the tickets, sales and log are now random, from fixed seeds. They used to go up in regular steps, so a model could work out a record's position from its id. That would have helped `focus`, which goes by position, more than `read`, which goes by character. The questions ask about the same records as before, with the new ids.
- 2026-12-23, before any run: the limit went from 8 to 16 tool calls. With random ids, eight questions have to look for a record or line in the middle. Reading on from the cut takes 4, 8, 9, 10, 10, 12, 13 and 16 calls, so 8 calls would have decided most of them rather than the view.
- 2026-12-23, before any run: cut+read also got `search`. Real agents can grep, `focus` can list one column of a table, and a weak baseline would make `show()` look better than it is.

- 2026-12-23, after one question (traceback-36) had been asked in all five conditions, all right: the owner asked not to use too many tokens. The stops went down from 1,500,000 input tokens to 400,000, with 60,000 for output, and **raw was dropped to save tokens**, since the main comparison doesn't need it. So there is no result for full output, apart from that one question, which is kept, disclosed and left out of the tables. That question counts towards the limits and isn't asked again. The questions, prompts, tools, scoring and library did not change.

## Adapter

`claude_code.py` runs the test through the Claude Code login on this computer. Claude Sonnet 5.6 at medium effort, one trial, with the hard stops above for one results file. Retries are off. It differs from `harness.py` in three ways:

- Claude Code runs the loop, so its own small additions to the prompt can't be ruled out. The tools are named `mcp__data__read`, `mcp__data__search` and `mcp__data__focus`.
- After 16 tool calls the tool stays visible but refuses, where the harness takes it away. A question that needs an 18th model call is stopped, and the run with it.
- If anything looks wrong (other tools, another model, an error), the run stops and that question isn't scored. Running the command again asks it again.

## Known weaknesses

- The library's authors wrote the test, and the data is synthetic and tidy.
- `search` counts matches and finds an id in one call, and show+focus has nothing like it. That favours cut+read on lookups and on some "whole" questions, such as counting WARN lines. If show+focus loses there, a search in `show()` may be what is missing, not a better view.
- A real agent could run code: `len(rows)`, a filter or a search. That would beat every condition here on many questions, and isn't tested.
- `cut` keeps only the start. Cutting out the middle instead would keep the end as well, and do better on some "edge" questions.
- For the table, `raw` is CSV. An agent that prints a DataFrame gets pandas' own short preview instead.
- The budget is an estimate. In o200k_base tokens the previews of `cut` and `show` differ somewhat in size.
- One model at one budget says little about others.

## Commands

    python -m evals check      # the whole test with a fake model
    python -m evals estimate   # calls and tokens of a real run, without a model
    python -m evals.claude_code RESULTS.jsonl           # says what a real run would do
    python -m evals.claude_code RESULTS.jsonl --spend   # a real run, which uses up Claude usage
