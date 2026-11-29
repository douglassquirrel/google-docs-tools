"""Every call the tools can make to Google is one that a command makes: nothing waits unused."""
import re
from pathlib import Path

import googledocstools
from googledocstools import google

PACKAGE = Path(googledocstools.__file__).parent


def test_every_call_to_google_is_made_by_some_command():
    used = "\n".join(path.read_text(encoding="utf-8") for path in PACKAGE.glob("*.py")
                     if path.name != "google.py")
    calls = [name for name in vars(google.Google) if not name.startswith("_")]
    assert calls
    unused = [name for name in calls if not re.search(r"session\.%s\(" % name, used)]
    assert unused == []
