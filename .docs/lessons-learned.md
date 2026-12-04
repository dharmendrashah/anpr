# Lessons learned

Every mistake gets an entry and a regression test. Read this before writing new code. Newest first.

| # | What went wrong | Root cause | Rule now | Test |
|---|---|---|---|---|
| L11 | I pushed a commit whose check script had just failed, because I joined the check and the push with `;` instead of `&&`. | A shell habit, not a decision. | Gate every commit and push on the check: `./scripts/check.sh && git commit ... && git push`. Never use `;` between a check and a push. | CI also fails such a commit, so it is caught and fixed fast. |
| L10 | CI failed because my local environment had Ultralytics installed and CI did not, so a `type: ignore` was needed locally and unused in CI. | Checked in a richer environment than CI. | Run `./scripts/check.sh` (clean environment, same steps as CI) before every push. Code must not depend on which optional libraries are installed. | `scripts/check.sh` reproduces CI; `load_yolo` uses `importlib` so typing is the same everywhere. |
| L9 | The same draft leftover (`if False else`) slipped in a third time, and a reminder rule did not stop it. | Relying on discipline instead of a check. | A rule that matters is enforced by a test. `tools/tests/test_repo_hygiene.py` fails the build on draft leftovers, placeholders and `print` in library code. | `test_no_draft_leftovers_anywhere`, `test_library_code_does_not_print`. It already caught the third occurrence. |
| L8 | I again wrote a meaningless line into a test draft (`... if False else ...`), the same slip as L6, while rushing. | Drafting a file in one go without reading it back. | After every new file, run the linter and read the file once before running tests. The test for a port must assert behaviour (copies, ordering, errors), not just import things. | `test_tasks_and_fakes.py` asserts the contracts the real adapters must also meet. |
| L7 | `sed -i` failed on macOS (BSD sed needs `-i ''`), and an `&&` chain silently skipped writing two source files, so tests ran against missing modules. | Assumed GNU tooling; chained a file write behind a fragile command. | Edit files with Python or the edit tool, not `sed -i`. Write each file in its own step and check it exists before running tests. | Tests fail loudly on missing modules; each step is re-run until green. |
| L6 | A test contained a leftover nonsense line (`... if False else True`) that asserted nothing. | Wrote a draft assertion, did not delete it. | Read every test back once; an assertion that cannot fail is a bug. Ruff and review both look for dead code. | `test_round_trip_through_pixels` now asserts real values. |
| L5 | The workspace root did not depend on the core package, so `pydantic` was not installed and every test failed to import. | Created the workspace without wiring the member into the root environment. | After creating a package, run its tests once from a clean `uv sync` before writing more. | CI runs `uv sync --locked` then the tests from scratch. |
| L4 | I reported "letters match 27%" using the **full plate** comparison, which also included digit errors. | Compared the wrong quantity, and wrote the number into a document before checking it. | Define the metric first, compute exactly that metric, and re-check any number before it goes into a document. I recomputed it (32% letters-only) and fixed the document. | Metric functions get their own unit tests with hand-made cases (planned in `anpr-core`). |
| L3 | A test harness failed because a module loaded by file path was not registered in `sys.modules` before a dataclass decorator ran. | Test setup differed from how the code really runs. | Import code under test the normal way; do not load by path. | Tests import packages normally. |
| L2 | A document table row was inserted after a blank line, so it rendered outside its table. | Text edit without re-reading the result. | After editing structured text, re-read the surrounding lines. | Link and structure checks in the docs validation script (planned). |
| L1 | I wrote an early claim about a plate rule from a search result that was actually about another country (Jordan, not Oman). | Trusted a source without checking its subject. | Check what a source is about before using it; cross-check numbers with a second source. | Not testable; recorded as a research rule. |

## How to add an entry

1. Write the failing test that reproduces the mistake.
2. Fix it.
3. Add a row above with the root cause and the rule.
