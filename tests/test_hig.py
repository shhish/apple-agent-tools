"""DocC table spans retain their values in the Markdown cache."""

import importlib.machinery
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin/hig"
loader = importlib.machinery.SourceFileLoader("hig", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
hig = importlib.util.module_from_spec(spec)
loader.exec_module(hig)


def cell(text):
    return [{"type": "paragraph", "inlineContent": [{"type": "text", "text": text}]}]


def test_rowspan_repeats_symbol_without_filling_unrelated_blanks():
    # Same coordinates and retained placeholders as Apple's icons.json.
    table = {
        "type": "table",
        "header": "row",
        "rows": [
            [cell("Action"), cell("Symbol")],
            [cell("Account"), cell("person.crop.circle")],
            [cell("User"), cell("")],
            [cell("Profile"), cell("")],
            [cell("Other"), cell("")],
        ],
        "extendedData": {
            "1_1": {"rowspan": 3, "colspan": 1},
            "2_1": {"rowspan": 0, "colspan": 1},
            "3_1": {"rowspan": 0, "colspan": 1},
        },
    }
    rendered = hig.blocks([table], {})
    assert rendered.splitlines() == [
        "| Action | Symbol |",
        "|---|---|",
        "| Account | person.crop.circle |",
        "| User | person.crop.circle |",
        "| Profile | person.crop.circle |",
        "| Other |  |",
    ]
    assert hig.blocks([table], {}) == rendered


def test_combined_rowspan_and_colspan_and_plain_table():
    table = {
        "type": "table",
        "rows": [
            [cell("Action"), cell("Icon"), cell("Symbol")],
            [cell("Shared"), cell(""), cell("star")],
            [cell(""), cell(""), cell("moon")],
        ],
        "extendedData": {
            "1_0": {"rowspan": 2, "colspan": 2},
            "1_1": {"rowspan": 0, "colspan": 0},
            "2_0": {"rowspan": 0, "colspan": 0},
            "2_1": {"rowspan": 0, "colspan": 0},
        },
    }
    assert "| Shared | Shared | star |\n| Shared | Shared | moon |" in hig.blocks([table], {})
    del table["extendedData"]
    assert "| Shared |  | star |\n|  |  | moon |" in hig.blocks([table], {})
    assert hig.blocks([{"type": "table", "rows": []}], {}) == ""
