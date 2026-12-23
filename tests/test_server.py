"""Calls the tools as an MCP client does, with iNaturalist's answers faked at the HTTP layer."""

import json
from functools import partial
from typing import Any

import httpx2
import pytest
from mcp import Client
from mcp.types import CallToolResult

from inaturalist_mcp import server
from inaturalist_mcp.client import INaturalist

pytestmark = pytest.mark.anyio

PLATYPUS = {
    "id": 43236,
    "name": "Ornithorhynchus anatinus",
    "preferred_common_name": "Platypus",
    "rank": "species",
    "observations_count": 5531,
    "default_photo": {"medium_url": "https://example.com/platypus/medium.jpg"},
}
TASMANIA = {
    "id": 6829,
    "display_name": "Tasmania, AU",
    "bounding_box_geojson": {
        "type": "Polygon",
        "coordinates": [[[143.8, -43.7], [143.8, -39.2], [148.5, -39.2], [148.5, -43.7]]],
    },
}
OBSERVATION = {
    "id": 12345,
    "taxon": PLATYPUS,
    "user": {"login": "naturelover"},
    "observed_on": "2026-03-15",
    "place_guess": "Hobart",
    "location": "-42.89,147.29",
    "quality_grade": "research",
    "photos": [{"url": "https://example.com/photos/1/square.jpg"}],
}


def page(*results: Any, total: int | None = None) -> dict[str, Any]:
    return {"total_results": len(results) if total is None else total, "results": list(results)}


class FakeAPI:
    """Answers each path with what `answers` holds for it, and keeps the requests."""

    def __init__(self) -> None:
        self.answers: dict[str, httpx2.Response | Exception | dict[str, Any]] = {}
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        answer = self.answers[request.url.path.removeprefix("/v2")]
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx2.Response) else httpx2.Response(200, json=answer)

    @property
    def query(self) -> dict[str, str]:
        """The last request's parameters, without `fields`."""
        query = dict(self.requests[-1].url.params)
        del query["fields"]
        return query


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeAPI:
    fake = FakeAPI()
    transport = httpx2.MockTransport(fake)
    monkeypatch.setattr(server, "INaturalist", partial(INaturalist, transport=transport))
    return fake


async def call(tool: str, **arguments: Any) -> CallToolResult:
    async with Client(server.mcp, raise_exceptions=True) as client:
        return await client.call_tool(tool, arguments)


async def data(tool: str, **arguments: Any) -> dict[str, Any]:
    result = await call(tool, **arguments)
    assert not result.is_error, result.content
    content: dict[str, Any] | None = result.structured_content
    assert content is not None
    # The text the model reads and the data an application reads are the same.
    assert json.loads(result.content[0].text) == content  # type: ignore[union-attr]
    return content


async def error(tool: str, **arguments: Any) -> str:
    result = await call(tool, **arguments)
    assert result.is_error
    return result.content[0].text  # type: ignore[union-attr]


async def test_every_tool_is_read_only_and_described() -> None:
    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools
    assert {tool.name for tool in tools} == {
        "search_observations",
        "get_species_counts",
        "search_taxa",
        "get_taxon",
        "search_places",
        "get_nearby_places",
        "search_projects",
        "get_similar_species",
        "inaturalist_search",
    }
    for tool in tools:
        assert tool.description
        assert tool.output_schema
        assert tool.annotations and tool.annotations.read_only_hint


async def test_requests_name_this_server(api: FakeAPI) -> None:
    api.answers["/taxa/autocomplete"] = page()
    await data("search_taxa", q="robin")
    agent = api.requests[0].headers["User-Agent"]
    assert agent.startswith("inaturalist-mcp/")
    assert "github.com/cvsouth/inaturalist-mcp" in agent


async def test_search_observations(api: FakeAPI) -> None:
    api.answers["/observations"] = page(OBSERVATION, total=1026)
    result = await data(
        "search_observations",
        lat=-42.9,
        lng=147.3,
        d1="2026-03-01",
        d2="2026-03-31",
        quality_grade="research",
        iconic_taxa=["Mammalia", "Aves"],
        page=2,
        per_page=5,
    )
    assert api.query == {
        "lat": "-42.9",
        "lng": "147.3",
        "radius": "10",
        "d1": "2026-03-01",
        "d2": "2026-03-31",
        "quality_grade": "research",
        "iconic_taxa": "Mammalia,Aves",
        "page": "2",
        "per_page": "5",
    }
    assert result["total"] == 1026
    assert result["observations"] == [
        {
            "id": 12345,
            "taxon": {
                "id": 43236,
                "name": "Ornithorhynchus anatinus",
                "common_name": "Platypus",
                "rank": "species",
            },
            "observer": "naturelover",
            "observed_on": "2026-03-15",
            "place": "Hobart",
            "location": "-42.89,147.29",
            "quality_grade": "research",
            "photo_url": "https://example.com/photos/1/medium.jpg",
            "url": "https://www.inaturalist.org/observations/12345",
        }
    ]


async def test_unidentified_observation_without_a_photo(api: FakeAPI) -> None:
    api.answers["/observations"] = page({"id": 1, "taxon": None, "photos": []})
    [observation] = (await data("search_observations"))["observations"]
    assert observation["taxon"] is None
    assert observation["photo_url"] is None


@pytest.mark.parametrize("tool", ["search_observations", "get_species_counts"])
async def test_names_are_matched_and_reported(api: FakeAPI, tool: str) -> None:
    api.answers["/search"] = page({"type": "place", "place": TASMANIA})
    api.answers["/taxa/autocomplete"] = page(PLATYPUS)
    api.answers["/observations"] = api.answers["/observations/species_counts"] = page()
    result = await data(tool, place_name="tasmania", taxon_name="platypus")
    assert result["matched_place"] == {"id": 6829, "name": "Tasmania, AU"}
    assert result["matched_taxon"]["name"] == "Ornithorhynchus anatinus"
    assert api.query["place_id"] == "6829"
    assert api.query["taxon_id"] == "43236"


async def test_ids_are_used_over_names(api: FakeAPI) -> None:
    api.answers["/observations"] = page()
    result = await data(
        "search_observations", place_name="x", place_id=1, taxon_name="y", taxon_id=2
    )
    assert len(api.requests) == 1
    assert api.query["place_id"] == "1"
    assert api.query["taxon_id"] == "2"
    assert result["matched_place"] is None


async def test_names_that_match_nothing(api: FakeAPI) -> None:
    api.answers["/search"] = api.answers["/taxa/autocomplete"] = page()
    assert "No place matches 'zzz'" in await error("search_observations", place_name="zzz")
    assert "matches 'zzz'" in await error("get_species_counts", taxon_name="zzz")


async def test_species_counts(api: FakeAPI) -> None:
    api.answers["/observations/species_counts"] = page({"count": 8, "taxon": PLATYPUS}, total=275)
    result = await data("get_species_counts", place_id=1)
    assert result["total"] == 275
    [species] = result["species"]
    assert species["count"] == 8
    assert species["taxon"]["url"] == "https://www.inaturalist.org/taxa/43236"
    assert species["taxon"]["photo_url"] == "https://example.com/platypus/medium.jpg"


async def test_search_taxa(api: FakeAPI) -> None:
    api.answers["/taxa/autocomplete"] = page(PLATYPUS)
    result = await data("search_taxa", q="platypus", is_active=True, rank="species")
    assert api.query == {
        "q": "platypus",
        "is_active": "true",
        "rank": "species",
        "per_page": "10",
    }
    assert result["taxa"][0]["common_name"] == "Platypus"


async def test_get_taxon(api: FakeAPI) -> None:
    api.answers["/taxa/43236"] = page(
        {
            **PLATYPUS,
            "is_active": True,
            "extinct": False,
            "wikipedia_summary": "The <b>platypus</b> is a mammal &amp; lays eggs. "
            + "Long. " * 200,
            "wikipedia_url": "https://en.wikipedia.org/wiki/Platypus",
            "ancestors": [{"id": 1, "name": "Animalia", "rank": "kingdom"}],
            "conservation_statuses": [
                {"status": "NT", "status_name": "near threatened", "authority": "IUCN Red List"},
                {"status": "EN", "place": {"display_name": "South Australia, AU"}},
            ],
        }
    )
    result = await data("get_taxon", taxon_id=43236)
    assert [a["name"] for a in result["ancestors"]] == ["Animalia"]
    assert result["conservation_statuses"] == [
        {"status": "near threatened", "authority": "IUCN Red List", "place": None},
        {"status": "EN", "authority": None, "place": "South Australia, AU"},
    ]
    assert result["summary"].startswith("The platypus is a mammal & lays eggs.")
    assert len(result["summary"]) <= 600


async def test_search_places(api: FakeAPI) -> None:
    api.answers["/search"] = page({"type": "place", "place": TASMANIA})
    result = await data("search_places", q="tasmania")
    assert api.query == {"q": "tasmania", "sources": "places", "per_page": "10"}
    assert result["places"] == [
        {
            "id": 6829,
            "name": "Tasmania, AU",
            "bounds": {"south": -43.7, "west": 143.8, "north": -39.2, "east": 148.5},
        }
    ]


async def test_nearby_places_stay_on_the_map(api: FakeAPI) -> None:
    place = {"id": 1, "display_name": "Somewhere", "bounding_box_geojson": None}
    api.answers["/places/nearby"] = {"results": {"standard": [place, place], "community": []}}
    result = await data("get_nearby_places", lat=89.9, lng=-179.9, per_page=1)
    assert api.query == {
        "nelat": "90",
        "nelng": "-179.4",
        "swlat": "89.4",
        "swlng": "-180",
        "per_page": "1",
    }
    assert result == {
        "standard": [{"id": 1, "name": "Somewhere", "bounds": None}],
        "community": [],
    }


async def test_search_projects(api: FakeAPI) -> None:
    project = {"id": 9, "title": "Bird count", "slug": "bird-count", "description": "<p>Count</p>"}
    api.answers["/projects"] = page(project)
    result = await data("search_projects", q="birds")
    assert api.query == {"q": "birds", "per_page": "10"}
    assert result["projects"] == [
        {
            "id": 9,
            "title": "Bird count",
            "description": "Count",
            "url": "https://www.inaturalist.org/projects/bird-count",
        }
    ]


async def test_similar_species(api: FakeAPI) -> None:
    api.answers["/identifications/similar_species"] = page({"count": 4, "taxon": PLATYPUS})
    result = await data("get_similar_species", taxon_id=1, place_id=2)
    assert api.query == {"taxon_id": "1", "place_id": "2"}
    assert result["species"][0]["count"] == 4


async def test_search_everything(api: FakeAPI) -> None:
    api.answers["/search"] = page(
        {"type": "taxon", "taxon": PLATYPUS},
        {"type": "place", "place": TASMANIA},
        {"type": "project", "project": {"id": 9, "title": "Bird count", "slug": "bird-count"}},
        {"type": "user", "user": {"id": 3, "login": "naturelover", "observations_count": 7}},
    )
    result = await data("inaturalist_search", q="x", sources=["taxa", "users"])
    assert api.query["sources"] == "taxa,users"
    assert [(r["type"], r["name"], r["url"].split("org/")[1]) for r in result["results"]] == [
        ("taxon", "Ornithorhynchus anatinus", "taxa/43236"),
        ("place", "Tasmania, AU", "places/6829"),
        ("project", "Bird count", "projects/bird-count"),
        ("user", "naturelover", "people/naturelover"),
    ]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (httpx2.Response(404, json=page()), "nothing with that ID"),
        (httpx2.Response(429), "Wait a minute"),
        (
            httpx2.Response(422, json={"errors": [{"path": "id.0", "message": "must be integer"}]}),
            "(422): id.0 must be integer",
        ),
        (httpx2.Response(503, text="<html>"), "(503)."),
        (httpx2.ReadTimeout("slow"), "took too long"),
        (httpx2.ConnectError("no route"), "Could not reach iNaturalist (ConnectError)"),
    ],
)
async def test_api_failures_are_tool_errors(
    api: FakeAPI, answer: httpx2.Response | Exception, message: str
) -> None:
    api.answers["/taxa/1"] = answer
    assert message in await error("get_taxon", taxon_id=1)


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("search_observations", {"lat": 54.0}, "both lat and lng"),
        ("search_projects", {"lng": -2.8}, "both lat and lng"),
        ("search_observations", {"d1": "last week"}, "valid date"),
        ("search_observations", {"lat": 91, "lng": 0}, "less than or equal to 90"),
        ("search_observations", {"per_page": 201}, "less than or equal to 200"),
        ("search_observations", {"quality_grade": "good"}, "'research'"),
        ("search_taxa", {"q": ""}, "at least 1 character"),
    ],
)
async def test_bad_arguments_never_reach_the_api(
    api: FakeAPI, tool: str, arguments: dict[str, Any], message: str
) -> None:
    assert message in await error(tool, **arguments)
    assert api.requests == []
