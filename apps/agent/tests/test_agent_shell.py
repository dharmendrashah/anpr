"""The real shell, with harmless programs."""

import sys
import time

from anpr_agent.shell import NOT_RUN, Running, ShellResult, SubprocessShell


def test_output_errors_and_the_exit_code_are_kept() -> None:
    code = "import sys; print('hello'); print('oops', file=sys.stderr); sys.exit(3)"
    result = SubprocessShell().run([sys.executable, "-c", code], 10)
    assert (result.code, result.out.strip(), result.err.strip()) == (3, "hello", "oops")
    assert not result.ok


def test_only_the_end_of_a_long_error_is_kept() -> None:
    code = "import sys; sys.stderr.write('a' * 5000 + 'END')"
    assert SubprocessShell().run([sys.executable, "-c", code], 10).err.endswith("END")
    assert len(SubprocessShell().run([sys.executable, "-c", code], 10).err) <= 300


def test_a_missing_program_and_a_program_that_takes_too_long_did_not_run() -> None:
    missing = SubprocessShell().run(["/no/such/program"], 5)
    assert missing.code == NOT_RUN
    assert "could not run" in missing.err
    slow = SubprocessShell().run([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)
    assert (slow.code, slow.err) == (NOT_RUN, "took too long")


def test_extra_environment_is_added_to_the_machines_not_instead_of_it() -> None:
    code = "import os; print(os.environ['ANPR_IMAGE'], 'PATH' in os.environ)"
    result = SubprocessShell().run([sys.executable, "-c", code], 10, env={"ANPR_IMAGE": "x:1"})
    assert result.out.strip() == "x:1 True"


def _finished(running: Running) -> ShellResult:
    for _ in range(100):
        result = running.poll()
        if result is not None:
            return result
        time.sleep(0.05)
    raise AssertionError("did not finish")


def test_a_started_program_is_polled_until_it_ends() -> None:
    code = "import sys; sys.stderr.write('bad'); sys.exit(2)"
    result = _finished(SubprocessShell().start([sys.executable, "-c", code]))
    assert (result.code, result.err) == (2, "bad")


def test_a_started_program_can_be_stopped() -> None:
    running = SubprocessShell().start([sys.executable, "-c", "import time; time.sleep(30)"])
    assert running.poll() is None
    running.kill()
    assert running.poll() is not None
    assert running.poll() is not None  # asking again is harmless


def test_a_program_that_cannot_start_is_already_finished() -> None:
    result = SubprocessShell().start(["/no/such/program"]).poll()
    assert result is not None
    assert result.code == NOT_RUN
