"""Checks that the real API still answers as the server expects. Run with: uv run pytest -m live"""

from typing import Any

import pytest
from mcp import Client

from inaturalist_mcp import server

pytestmark = [pytest.mark.anyio, pytest.mark.live]


@pytest.mark.parametrize(
    ("tool", "arguments", "results"),
    [
        (
            "search_observations",
            {"taxon_name": "platypus", "place_name": "Tasmania"},
            "observations",
        ),
        ("get_species_counts", {"lat": 54.05, "lng": -2.8, "iconic_taxa": ["Aves"]}, "species"),
        ("search_taxa", {"q": "robin", "rank": "species"}, "taxa"),
        ("get_taxon", {"taxon_id": 43236}, "ancestors"),
        ("search_places", {"q": "Lancaster"}, "places"),
        ("get_nearby_places", {"lat": 54.05, "lng": -2.8}, "standard"),
        ("search_projects", {"q": "birds"}, "projects"),
        ("get_similar_species", {"taxon_id": 12727}, "species"),
        ("inaturalist_search", {"q": "monarch"}, "results"),
    ],
)
async def test_tool(tool: str, arguments: dict[str, Any], results: str) -> None:
    async with Client(server.mcp, raise_exceptions=True) as client:
        result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    assert result.structured_content and result.structured_content[results]
