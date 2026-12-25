"""A document with tabs. Every command works in the first tab alone: one that writes refuses unless
the address names that tab, and any other says which tab it read, and of how many."""
import pytest

from tests.tier2 import conftest
from tests.tier2.conftest import DOC_ID, DOC_NAME
from tests.tier2.test_check_doc_format import book
from tests.tier2.test_refused_or_not_known import NAMES, WRITES

ADDRESS = "https://docs.google.com/document/d/%s/edit" % DOC_ID
TABS = [("t.0", "Draft one", [("t.sub", "Notes")]), ("t.abc", "Draft two")]
READS = [("read", ()), ("count", ()), ("typography", ()), ("doc_format", ()), ("watch", ()),
         ("replace", ("--list",))]


@pytest.fixture
def run(request, fake, monkeypatch):
    """Run the command under test on the document given in a way of the test's own."""
    fixture, argv = request.param[:2]
    command = request.getfixturevalue(fixture)
    if fixture == "doc_format":
        command.document(book())

    def go(document=DOC_ID, tabs=TABS):
        if tabs:
            fake.files[DOC_ID]["tabs"] = tabs
        monkeypatch.setattr(conftest, "DOC_ID", document)
        if fixture == "replace" and "--list" in argv:
            return command(document, *argv, defaults=False)
        return command(*argv)

    return go


@pytest.mark.parametrize("run", WRITES, ids=NAMES, indirect=True)
@pytest.mark.parametrize("document,told", [
    (DOC_ID, "does not say which"), (ADDRESS, "does not say which"),
    (ADDRESS + "?tab=t.abc", 'names the tab "Draft two"'),
    (ADDRESS + "?usp=sharing&tab=t.sub#heading=h.1", 'names the tab "Notes"'),
    (ADDRESS + "?tab=t.gone", "names a tab that is not in the document (t.gone)")])
def test_a_command_that_writes_refuses_unless_the_address_names_the_first_tab(
        run, fake, document, told):
    result = run(document)
    assert result.code == 5 and fake.writes() == []
    assert "has 3 tabs" in result.err and DOC_NAME in result.err and told in result.err
    assert 'the first, "Draft one"' in result.err and "Nothing was changed" in result.err
    assert ADDRESS + "?tab=t.0" in result.err


@pytest.mark.parametrize("run", WRITES, ids=NAMES, indirect=True)
def test_a_command_that_writes_works_when_the_address_names_the_first_tab(run, fake):
    result = run(ADDRESS + "?tab=t.0")
    assert result.code in (0, 1) and result.err == "" and fake.writes() != []


@pytest.mark.parametrize("run", WRITES, ids=NAMES, indirect=True)
def test_a_command_that_writes_refuses_an_only_tab_that_is_not_the_one_named(run, fake):
    result = run(ADDRESS + "?tab=t.gone", tabs=None)
    assert result.code == 5 and fake.writes() == []
    assert "has 1 tab," in result.err and "t.gone" in result.err


@pytest.mark.parametrize("run", READS, ids=[name for name, _ in READS], indirect=True)
@pytest.mark.parametrize("document", [DOC_ID, ADDRESS, ADDRESS + "?tab=t.0"])
def test_a_command_that_reads_says_which_tab_it_read_and_of_how_many(run, fake, document):
    result = run(document)
    assert result.code in (0, 1) and fake.writes() == []
    assert result.err.split(": ", 1)[1] == (
        'only the first tab of the document\'s 3, "Draft one", was read.\n')


@pytest.mark.parametrize("run", READS, ids=[name for name, _ in READS], indirect=True)
@pytest.mark.parametrize("tabs,named,told", [
    (TABS, "t.abc", 'names the tab "Draft two"'),
    (TABS, "t.gone", "names a tab that is not in the document (t.gone)"),
    (None, "t.gone", "names a tab that is not in the document (t.gone)")])
def test_a_command_that_reads_refuses_the_address_of_another_tab(run, tabs, named, told):
    result = run(ADDRESS + "?tab=" + named, tabs=tabs)
    assert result.code == 5 and result.out == ""
    assert told in result.err and ADDRESS + "?tab=t.0" in result.err


@pytest.mark.parametrize("run", READS, ids=[name for name, _ in READS], indirect=True)
def test_what_a_command_that_reads_prints_otherwise_is_the_same_with_tabs(run, fake):
    assert run(tabs=None).err == ""
    assert "Draft" not in run().out


def test_a_dry_run_refuses_as_the_run_would(edit, fake):
    fake.files[DOC_ID]["tabs"] = TABS
    result = edit("--dry-run")
    assert result.code == 5 and "has 3 tabs" in result.err and result.out == ""


def test_watching_for_a_while_says_which_tab_it_reads_once(watch, fake):
    fake.files[DOC_ID]["tabs"] = TABS
    assert watch().code == 0
    result = watch("--wait", "--every", "60", "--for", "300")
    assert result.code == 6 and result.err.count("only the first tab") == 1


# --- no revision -------------------------------------------------------------------------------

CHANGES = [each for each in zip(WRITES, NAMES) if each[0][0] != "comment"]


@pytest.mark.parametrize("run", [each for each, _ in CHANGES], indirect=True,
                         ids=[name for _, name in CHANGES])
def test_a_document_google_gives_no_revision_of_is_not_written_to(run, fake):
    fake.files[DOC_ID]["no_revision"] = True
    result = run(tabs=None)
    assert result.code == 5 and fake.writes() == []
    assert "Google gave no revision" in result.err and "Nothing was changed" in result.err


def test_a_comment_needs_no_revision(comment, fake):
    fake.files[DOC_ID]["no_revision"] = True
    assert comment("--add", "Hi", "--on", "the test squad").code == 0


def test_a_format_check_that_changes_nothing_needs_no_revision(doc_format, fake):
    doc_format.document(book())
    fake.files[DOC_ID]["no_revision"] = True
    result = doc_format()
    assert result.code in (0, 1) and result.err == ""


@pytest.mark.xfail(strict=True, reason="waiting for the code")
def test_a_tab_taken_out_during_a_long_watch_ends_it_and_the_next_tab_is_not_read_for_it(watch, fake):
    fake.files[DOC_ID]["tabs"] = [("t.abc", "Draft two"), ("t.0", "Draft one")]
    address = [ADDRESS + "?tab=t.abc", "--snapshot", str(watch.file)]
    assert watch(*address, defaults=False).code == 0
    kept = watch.file.read_bytes()

    def taken_out():
        fake.files[DOC_ID]["tabs"] = [("t.0", "Draft one")]
        watch.document(["The other tab's text."])

    watch.time.then[2] = taken_out
    result = watch(*address, "--wait", "--every", "60", "--for", "600", defaults=False)
    assert result.code == 5 and result.out == ""
    assert "names a tab that is not in the document (t.abc)" in result.err
    assert len(watch.time.slept) == 2 and watch.file.read_bytes() == kept
