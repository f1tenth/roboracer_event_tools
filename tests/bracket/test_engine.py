"""The engine (static/engine.js) and the viewer's pure parts, tested in headless Chrome.

One page loads engine.js, view.js and engine_tests.js and writes every case's result into
the DOM (the `engine_run` fixture in conftest.py); each case below is one pytest test
reading that result.
"""

from __future__ import annotations

import pytest

CASES = [
    "generate_valid_topup", "generate_valid_bye", "generate_valid_other_car_counts",
    "seed_order_simulation_ranks_by_seed", "short_losers_final", "text_round_trip",
    "iros_structure_is_generated_text", "iros_nine_places", "h2h_two_way", "h2h_three_way",
    "h2h_level_then_wins", "h2h_level_then_seconds", "h2h_level_then_seed_then_slot",
    "non_entrant_results_cleared", "class_preset_14_teams", "structure_code", "csv_parser",
    "csv_url", "read_sheet", "to_state", "generate_valid_7_and_8_cars", "read_sheet_sheet_names",
    "stored_heats_vetted_one_by_one", "read_sheet_last_complete_row_counts", "read_sheet_header_rules",
    "read_sheet_html_answer", "refresh_clamped", "schedule_break_inside_series", "parser_awkward",
    "prototype_named_ids",
]


def test_every_case_ran(engine_run):
    assert sorted(engine_run["cases"]) == sorted(CASES)
    # 2 to 32 teams in both modes, 2 to 16 teams with 2, 3, 5 and 6 cars, 2 to 24 teams with
    # 7 and 8 cars in both modes, the class preset, and one structure with non-ASCII seed ids.
    assert len(engine_run["structures"]) == 31 * 2 + 15 * 4 + 23 * 2 * 2 + 1 + 1


@pytest.mark.parametrize("name", CASES)
def test_case(engine_run, name):
    result = engine_run["cases"].get(name)
    assert result is not None, f"case {name} did not run"
    assert result["ok"], result["detail"]


def test_engine_has_no_page_rebuilding_or_dom(h):
    """engine.js stays pure: no DOM, no page rebuilding, no browser storage."""
    text = (h.STATIC / "engine.js").read_text(encoding="utf-8")
    for word in ("document", "window", "buildDocument", "signature", "Storage", "fetch("):
        assert word not in text, word
