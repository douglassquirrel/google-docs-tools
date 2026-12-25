"""Being stopped while something must not be left half done: by Ctrl-C (SIGINT), by `kill` or a
time limit (SIGTERM), or by the Terminal window closing (SIGHUP)."""
import contextlib
import signal

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class ToldToStop(BaseException):
    """A signal to stop. Like KeyboardInterrupt it is no Exception, so that nothing on its way
    takes it for a fault to report and go on from."""

    def __init__(self, number):
        super().__init__(number)
        self.exit_code = 128 + number  # as a shell gives it


class Stops:
    """The signals to stop, held (noted, and no more) or heeded (raised as ToldToStop). Only the
    first is ever raised: a closed window can send two, and the second must not cut short the
    putting right that the first began."""

    def __init__(self):
        self._held = True
        self._told = None

    def take(self, number, frame):
        """The handler of the signals."""
        if self._told is None:
            self._told = number
            if not self._held:
                self._held = True
                raise ToldToStop(number)

    def heed(self):
        """From here a signal is raised at once; one that was held is raised now."""
        self._held = False
        if self._told is not None:
            self._held = True
            raise ToldToStop(self._told)

    def hold(self):
        """From here a signal is only noted."""
        self._held = True


@contextlib.contextmanager
def held():
    """Within it, signals to stop are held; it gives the Stops, to heed them for a while. A signal
    that was ignored before, as under nohup, stays ignored."""
    stops, before = Stops(), {}
    try:
        for each in SIGNALS:
            handler = signal.getsignal(each)
            if handler is not signal.SIG_IGN:
                before[each] = handler
                signal.signal(each, stops.take)
        yield stops
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)
