"""How a run ends, where the commands' own tests do not reach."""
import argparse
import signal

import pytest

from googledocstools.cli import Stop, run


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_a_stop_that_comes_as_a_message_is_on_its_way_does_not_take_its_place(capsys, number):
    def go(args, progress):
        try:
            raise Stop(4, "STILL SHARED: a copy")
        finally:
            signal.raise_signal(number)

    assert run("a-command", argparse.ArgumentParser(), [], go) == 4
    assert capsys.readouterr().err == "a-command: STILL SHARED: a copy\n"
