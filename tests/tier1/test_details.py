"""What watch-doc keeps of a document besides its text, where the command's own tests do not reach."""
from googledocstools import details
from tests.conftest import DELETED, described


def test_a_suggestion_in_a_table_is_kept_with_its_cells_words():
    document = described(["Before."])
    cell = described([[("in ", {}), ("a cell", {DELETED: ["s1"]})]])["body"]["content"][1:]
    document["body"]["content"].append({"table": {"tableRows": [{"tableCells": [{"content": cell}]}]}})
    assert details.kept(document, [])["suggestions"] == {"deletion s1": ["a cell", "in a cell"]}
