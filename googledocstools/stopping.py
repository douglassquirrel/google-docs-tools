"""Being stopped while something must not be left half done: by Ctrl-C (SIGINT), Ctrl-\\ (SIGQUIT),
`kill` or a time limit (SIGTERM), or the Terminal window closing (SIGHUP).

lobster-tools' whole.py holds the same signals back, but only to the end; here a stop must also be
able to cut short the change to the document, so that taking a sharing back can begin at once."""
import contextlib
import signal

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)


def _exit_code(number):
    """The exit code of a run ended by a signal, as a shell gives it."""
    return 128 + number


class ToldToStop(BaseException):
    """A signal to stop. Like KeyboardInterrupt it is no Exception, so that nothing on its way
    takes it for a fault to report and go on from."""

    def __init__(self, number):
        super().__init__(number)
        self.exit_code = _exit_code(number)


class Stops:
    """The signals to stop, held (noted, and no more) or heeded (raised as ToldToStop). Only the
    first is ever raised: a closed window can send two, and the second must not cut short the
    putting right that the first began. on_stop() is called when the first comes, either way."""

    def __init__(self, on_stop):
        self._on_stop = on_stop
        self._held = True
        self._told = None  # the first signal that came
        self._raised = False

    def take(self, number, frame):
        """The handler of the signals."""
        if self._told is None:
            self._told = number
            if self._on_stop is not None:
                self._on_stop()
            if not self._held:
                self._raise()

    def _raise(self):
        self._held = self._raised = True
        raise ToldToStop(self._told)

    def heed(self):
        """From here a signal is raised at once; one that was held is raised now."""
        self._held = False
        if self._told is not None:
            self._raise()

    def hold(self):
        """From here a signal is only noted."""
        self._held = True

    def unheeded(self):
        """The exit code for a signal that came and was only noted; None if there was none."""
        return None if self._told is None or self._raised else _exit_code(self._told)


@contextlib.contextmanager
def held(on_stop=None, no_halt=False):
    """Within it, signals to stop are held; it gives the Stops, to heed them for a while. A signal
    that was ignored before, as under nohup, stays ignored. With no_halt, Ctrl-Z does nothing."""
    stops, before = Stops(on_stop), {}
    try:
        for each in SIGNALS + ((signal.SIGTSTP,) if no_halt else ()):
            handler = signal.getsignal(each)
            if handler is not signal.SIG_IGN:
                before[each] = handler
                signal.signal(each, signal.SIG_IGN if each == signal.SIGTSTP else stops.take)
        yield stops
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)
