# Second test: show() with focus and find

Written on 2026-12-23, before any model has seen these questions. The first test is in `../DESIGN.md`, its results in `../results/README.md`.

## Why a second test

In the first test, cut-off text with read and search got 23 of 23 right and `show()` with `focus` got 20 of 23. After that, `show()` got a search (`find`) and one key of many rows (`rows[a:b].name`), partly because of those failures. This test is of the library as it was in commit 7a0a373. The library, the prompts and the tool descriptions aren't changed for these questions. The two tests aren't pooled: they have different questions and different versions of the library.

## What stays the same

The code for the views, `read`, `search`, scoring and intervals is the first test's, unchanged. So are the instructions, the budget of 500 tokens for every view and tool result, the limit of 16 tool calls, the model (Claude Sonnet 5.6) and its effort (medium).

| Name | First view | Tools |
|---|---|---|
| cut | the start of the text, and a note of how much there is | none |
| cut+read | the same | `read(start, stop)` and `search(text, start)` |
| show | `show(obj, 500)` | none |
| show+focus | the same | `focus(path)` and `find(text, path)` |

Both pairs of tools are described in about the same detail. The description of `focus` now mentions `users[10:20].name`, as the library's own guide does.

## Data and questions

Six new made-up datasets from fixed seeds: a library's books, members and loans (three linked lists), a machine as a tree of parts, a DataFrame of weather readings, a handbook as one text, a list of dataclass objects, and a dict of devices by name. Reading all of a text takes 5 to 11 calls of `read` after the first view, so the limit of 16 calls doesn't by itself decide against cut+read.

There are 24 questions in `questions.json`, one for each group and dataset. The first test's questions left the baseline no room to do better, so these are meant to be harder. The answers were worked out from the data by code. The questions were written without looking at `show()` output for them.

| Group | What it takes | Expected to favour |
|---|---|---|
| pair | count records by two values that stand next to each other in the text | cut+read: one search for both values gives the count, and `find` can't match across two values |
| join | follow a reference from one part to another, once or twice | neither |
| compare | filter by one value, then find the largest or smallest of another | show+focus where the data is a table (library, shipments); cut+read where it isn't (machine, handbook, devices) |
| anomaly | find the one odd record, with nothing to search for | show+focus where columns can be compared (library, weather, shipments); neither elsewhere |

The field `favours` holds our guess for each question: cut+read 8, show+focus 6, none 10.

## What is compared

- **Main comparison:** accuracy of show+focus minus cut+read, paired by question, with the first test's 95% bootstrap interval over questions.
- **Second, fixed beforehand:** input tokens per question of show+focus minus cut+read, with the same kind of interval, and accuracy of show minus cut.

We say that `show()` with its tools helps only if the interval for the main comparison is entirely above zero. If it's entirely below zero, we say that it does worse. Otherwise we say that this test can't tell. The second comparisons don't change that verdict. With the 12 to 24 questions that fit, a difference smaller than roughly 20 to 25 points will probably end up as "can't tell". If both get nearly everything right, the accuracy says little and we say so.

Also reported: wrong and unknown answers, results by group, output tokens, calls, every question that show+focus or cut+read got wrong, and how often `find` and `rows[a:b].name` were used.

## Stops

400,000 input tokens (cached input included) and 60,000 output tokens (thinking included), counted apart from the first test, with the trial question included. As in the first test, a question isn't started if half as much again as the average so far no longer fits.

The order is fixed (seed 61): every four questions in a row have one from each group, so a run that stops early is still balanced. It starts with one trial question in all four conditions. If that works, and at least 12 questions look to fit, the run goes on, and the trial question counts as a normal question. A run that stops early is reported as a smaller test. Nothing is asked twice, except after a fault in the harness, inside the same limits and disclosed.

## Known weaknesses

- The library's authors wrote the test, knowing how the library works and how the first test went. The data is synthetic and tidy.
- An agent that can run code would answer most of these with a line of Python. That isn't tested.
- Few questions, one model, one budget, one try for each question.
- The rest of the first test's list holds here as well.

## Commands

    python -m evals.claude_code --test second RESULTS.jsonl           # says what it would do
    python -m evals.claude_code --test second RESULTS.jsonl --spend   # uses up Claude usage

`FROZEN.json` holds hashes of this test, the library and the first views, and a run refuses to start if they differ.
