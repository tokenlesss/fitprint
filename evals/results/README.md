# Results

The two tests have different questions and different versions of the library, so don't add them up.

The project's history before its first public commit isn't published, so commit ids such as 7a0a373 can't be looked up. `../FROZEN.json` and `../second/FROZEN.json` hold a hash of the library files that each test used. Costs and commit ids were taken out of the raw records before publishing. Nothing else in them was changed. The `test` hashes were taken again for 0.1.0, after names in the test's code had changed. The questions, the right answers and the data are the same as when the tests ran.

## Second test, 2026-12-23, Claude Sonnet 5.6, medium effort

Raw records: `2026-12-23-sonnet-second.jsonl`. The rules were fixed beforehand in `../second/DESIGN.md`. The library was commit 7a0a373, with `find` and `rows[a:b].name`.

**Verdict: this test can't tell whether `show()` helps.** With tools, both conditions got all 16 questions right, so accuracy couldn't show a difference. The questions were meant to be harder than the first test's, and weren't hard enough. The main comparison is 0.0 points. Its bootstrap interval is 0.0 to 0.0 only because no question came out differently. It doesn't mean that the two are equally good: 16 of 16 fits a true rate as low as 81%.

This was a smaller test than planned: the first 16 of 24 questions in the fixed order, four from each group. It stopped because the next question would probably have passed the limit of 400,000 input tokens. In all it used at most 151 model calls, 372,146 input tokens and 26,785 output tokens. Nothing was asked twice.

| condition | right | 95% interval (Wilson) | wrong | unknown | input tokens | output tokens | model calls | tool calls | tool errors |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| cut | 0/16 (0%) | 0% to 19% | 0 | 16 | 20,611 | 3,543 | 16 | 0 | 0 |
| cut+read | 16/16 (100%) | 81% to 100% | 0 | 0 | 183,544 | 9,505 | 63 | 81 | 6 |
| show | 0/16 (0%) | 0% to 19% | 0 | 16 | 20,713 | 3,177 | 16 | 0 | 0 |
| show+focus | 16/16 (100%) | 81% to 100% | 0 | 0 | 147,278 | 10,560 | 56 | 104 | 3 |

Every group (pair, join, compare, anomaly) came out the same: 4/4 with tools, 0/4 without.

The second comparisons, fixed beforehand:

- **Input tokens:** show+focus used 2,267 fewer per question than cut+read (9,205 against 11,472), with a 95% interval from 5,714 fewer to 1,147 more. That can't tell either. More than half of the total gap comes from one question, weather-compare, the trial question.
- **Without tools:** show minus cut is 0.0 points. Neither preview could answer any of these questions, and both said UNKNOWN every time.

How the tools were used:

- `find`: 39 calls, in 13 of 16 questions. `focus`: 65 calls, in 12.
- One key of many rows (`rows[a:b].name`): 7 calls, in 3 questions. In weather-compare it took 3 calls to list the wind column, where cut+read went through 6 pages of matches.
- show+focus needed more input tokens than cut+read on 4 of 16 questions. It was worst on machine-anomaly (19 calls: `find` can't look for a key that isn't there) and handbook-join (`find` shows the text around a match, but the model still asked for each rule again).
- Six of cut+read's calls, all in devices-anomaly, failed because `read` needs a `stop`. That made its token count on that question a bit higher than it had to be.

One decision during the run: it was to go on after the trial question only if at least 12 questions looked to fit. At the trial question's own cost (37,044 input tokens) only 10 would have. It was of an expensive kind, so the estimate used the first test's costs by kind instead, which gave about 14.

**Do the two tests agree?** On the main question, yes: neither shows that `show()` with its tools beats cut-off text with read and search. The first leaned against it (20/23 against 23/23) and this one is level. The questions differ, so this doesn't show that `find` closed the gap. Without tools they differ: the first test found +34.8 points for `show()`, this one nothing. The first had questions about counts, columns and the ends of the data, which a preview can answer, and this one had none.

## First test, 2026-12-23, Claude Sonnet 5.6, medium effort

Raw records: `2026-12-23-sonnet.jsonl`. The rules were fixed beforehand in `../DESIGN.md`.

**The library has changed since.** These results are for the version at that time (`library` hash in `../FROZEN.json`). Search (`find`) and `rows[a:b].name` were added afterwards, partly because of what is described below, so they aren't tested here. The second test above has them.

Later versions of `show()` keep the errors of a log. That puts the answer to `log-18` ("What error code does the ERROR line give?") in the first view, though the test calls it an omitted part. The results here are from before that and stay as they are. They say nothing about later versions, and a new run needs new questions.

**Verdict: this test can't tell whether `show()` helps, and what it found points the other way.** The main comparison, show+focus minus cut+read, is -13.0 points (95% interval -30.4 to 0.0). The interval isn't entirely above or below zero.

This was a smaller test than planned: the first 23 of 36 questions in the fixed order. It stopped because the next question would probably have passed the limit of 400,000 input tokens. Full output wasn't tested, to save tokens, apart from one trial question.

| condition | right | 95% interval (Wilson) | wrong | unknown | input tokens | output tokens | model calls | tool calls |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| cut | 5/23 (22%) | 10% to 42% | 0 | 18 | 28,960 | 4,383 | 23 | 0 |
| cut+read | 23/23 (100%) | 86% to 100% | 0 | 0 | 155,425 | 8,769 | 62 | 56 |
| show | 13/23 (57%) | 37% to 74% | 0 | 10 | 29,411 | 3,518 | 23 | 0 |
| show+focus | 20/23 (87%) | 68% to 95% | 0 | 3 | 167,862 | 11,932 | 44 | 144 |

| right, by kind | shape | omitted | whole | edge | control |
|---|--:|--:|--:|--:|--:|
| cut | 0/4 | 2/8 | 0/4 | 2/6 | 1/1 |
| cut+read | 4/4 | 8/8 | 4/4 | 6/6 | 1/1 |
| show | 4/4 | 2/8 | 0/4 | 6/6 | 1/1 |
| show+focus | 4/4 | 7/8 | 2/4 | 6/6 | 1/1 |

Without tools, `show()` did better than cut text: +34.8 points (95% interval +17.4 to +56.5). That was the second comparison, not the main one.

All three failures of show+focus (tickets-04, tickets-06, sales-14) have the same likely cause. The model had to look through a whole table, paged through it, and ran out of its 16 tool calls. `focus` can't search, and in these three the model never used `{a:b}` to list one column. In tickets-06 it first tried `tickets[0:90].priority`, which isn't a valid path.

One right answer of `show` alone (traceback-36) came from the model's knowledge of Python's json module, not from the view. It said so itself.
