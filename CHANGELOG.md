# Changelog

## 0.2.0 (2026-12-28)

- `show(error)` for a failed `subprocess.run(..., check=True)` shows what the command wrote to stderr and stdout. The message alone only gives the exit status.
- `show(error)` for a failed response of requests or httpx shows the body of the response, if it was read.
- With little room, an exception keeps its message, the root cause and the end of the error output, and leaves out frames first. Below about 200 tokens there was often only `<ConnectError, all omitted: budget too small>`.
- Finished commands (`CompletedProcess`), `argparse` results, emails, and zip and tar archives are shown by their parts, not as one long `repr` or a bare name.
- The names of rows and columns of a pandas MultiIndex are no longer cut when they are short.

## 0.1.0 (2026-12-26)

First release.
