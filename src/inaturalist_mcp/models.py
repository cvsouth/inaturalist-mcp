"""What the tools return, and how each is read from iNaturalist's API.

Each FIELDS constant asks the API for the fields its model reads, and no others: without it an
observation is about 50 KB.
"""

import html
import re
import textwrap
from typing import Any, Literal, Self

from pydantic import BaseModel, Field

SITE = "https://www.inaturalist.org"

TAXON_FIELDS = (
    "(id:!t,name:!t,preferred_common_name:!t,rank:!t,observations_count:!t,"
    "default_photo:(medium_url:!t))"
)
TAXON_DETAILS_FIELDS = (
    "(id:!t,name:!t,preferred_common_name:!t,rank:!t,observations_count:!t,is_active:!t,"
    "extinct:!t,wikipedia_summary:!t,wikipedia_url:!t,default_photo:(medium_url:!t),"
    "ancestors:(id:!t,name:!t,preferred_common_name:!t,rank:!t),"
    "conservation_statuses:(status:!t,status_name:!t,authority:!t,place:(display_name:!t)))"
)
SPECIES_COUNT_FIELDS = f"(count:!t,taxon:{TAXON_FIELDS})"
OBSERVATION_FIELDS = (
    "(id:!t,observed_on:!t,place_guess:!t,location:!t,quality_grade:!t,user:(login:!t),"
    "taxon:(id:!t,name:!t,preferred_common_name:!t,rank:!t),photos:(url:!t))"
)
PLACE_FIELDS = "(id:!t,display_name:!t,bounding_box_geojson:!t)"
PROJECT_FIELDS = "(id:!t,title:!t,slug:!t,description:!t)"
SEARCH_FIELDS = (
    "(type:!t,taxon:(id:!t,name:!t,preferred_common_name:!t,rank:!t,observations_count:!t),"
    "place:(id:!t,display_name:!t),project:(id:!t,title:!t,slug:!t),"
    "user:(id:!t,login:!t,name:!t,observations_count:!t))"
)


def _plain(text: str | None, width: int) -> str | None:
    """`text` without its HTML, on one line, cut at a word to `width` characters."""
    if not text:
        return None
    words = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return textwrap.shorten(words, width, placeholder=" …") or None


class TaxonName(BaseModel):
    id: int
    name: str = Field(description="Scientific name")
    common_name: str | None = None
    rank: str

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        return cls(**cls._values(data))

    @classmethod
    def _values(cls, data: dict[str, Any]) -> dict[str, Any]:
        return {**data, "common_name": data.get("preferred_common_name")}


class Taxon(TaxonName):
    observations_count: int | None = None
    photo_url: str | None = None
    url: str

    @classmethod
    def _values(cls, data: dict[str, Any]) -> dict[str, Any]:
        return {
            **super()._values(data),
            "photo_url": (data.get("default_photo") or {}).get("medium_url"),
            "url": f"{SITE}/taxa/{data['id']}",
        }


class ConservationStatus(BaseModel):
    status: str
    authority: str | None = None
    place: str | None = Field(None, description="Where it applies. Null means worldwide")

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        return cls(
            status=data.get("status_name") or data.get("status") or "unknown",
            authority=data.get("authority"),
            place=(data.get("place") or {}).get("display_name"),
        )


class TaxonDetails(Taxon):
    is_active: bool = Field(True, description="False when iNaturalist has replaced this taxon")
    extinct: bool = False
    ancestors: list[TaxonName] = Field(description="From kingdom down to the parent")
    conservation_statuses: list[ConservationStatus]
    summary: str | None = Field(None, description="Start of the Wikipedia article")
    wikipedia_url: str | None = None

    @classmethod
    def _values(cls, data: dict[str, Any]) -> dict[str, Any]:
        return {
            **super()._values(data),
            "ancestors": [TaxonName.read(a) for a in data.get("ancestors") or []],
            "conservation_statuses": [
                ConservationStatus.read(s) for s in data.get("conservation_statuses") or []
            ],
            "summary": _plain(data.get("wikipedia_summary"), 600),
        }


class SpeciesCount(BaseModel):
    count: int
    taxon: Taxon

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        return cls(count=data["count"], taxon=Taxon.read(data["taxon"]))


class Observation(BaseModel):
    id: int
    taxon: TaxonName | None = Field(None, description="Null when not identified yet")
    observer: str | None = None
    observed_on: str | None = None
    place: str | None = Field(None, description="As the observer described it")
    location: str | None = Field(
        None, description="Latitude,longitude. Approximate for threatened species"
    )
    quality_grade: str | None = None
    photo_url: str | None = None
    url: str

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        photos = data.get("photos") or []
        return cls(
            id=data["id"],
            taxon=TaxonName.read(data["taxon"]) if data.get("taxon") else None,
            observer=(data.get("user") or {}).get("login"),
            observed_on=data.get("observed_on"),
            place=data.get("place_guess"),
            location=data.get("location"),
            quality_grade=data.get("quality_grade"),
            photo_url=photos[0]["url"].replace("/square.", "/medium.") if photos else None,
            url=f"{SITE}/observations/{data['id']}",
        )


class PlaceName(BaseModel):
    id: int
    name: str


class Bounds(BaseModel):
    south: float
    west: float
    north: float
    east: float


class Place(PlaceName):
    bounds: Bounds | None = None

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        box = data.get("bounding_box_geojson")
        bounds = None
        if box:
            lngs, lats = zip(*(point[:2] for point in box["coordinates"][0]), strict=True)
            bounds = Bounds(south=min(lats), west=min(lngs), north=max(lats), east=max(lngs))
        return cls(id=data["id"], name=data["display_name"], bounds=bounds)


class Project(BaseModel):
    id: int
    title: str
    description: str | None = None
    url: str

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        return cls(
            id=data["id"],
            title=data["title"],
            description=_plain(data.get("description"), 300),
            url=f"{SITE}/projects/{data.get('slug') or data['id']}",
        )


class SearchResult(BaseModel):
    type: Literal["taxon", "place", "project", "user"]
    id: int
    name: str
    common_name: str | None = None
    observations_count: int | None = None
    url: str

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        kind = data["type"]
        record = data[kind]
        paths = {
            "taxon": f"taxa/{record['id']}",
            "place": f"places/{record['id']}",
            "project": f"projects/{record.get('slug') or record['id']}",
            "user": f"people/{record.get('login')}",
        }
        names = {"taxon": "name", "place": "display_name", "project": "title", "user": "login"}
        return cls(
            type=kind,
            id=record["id"],
            name=record[names[kind]],
            common_name=record.get("preferred_common_name"),
            observations_count=record.get("observations_count"),
            url=f"{SITE}/{paths[kind]}",
        )


class _Matched(BaseModel):
    matched_place: PlaceName | None = Field(None, description="What place_name was taken to mean")
    matched_taxon: TaxonName | None = Field(None, description="What taxon_name was taken to mean")


class Observations(_Matched):
    total: int
    page: int
    observations: list[Observation]


class SpeciesCounts(_Matched):
    total: int = Field(description="How many species match, of which the most observed are listed")
    species: list[SpeciesCount]


class Taxa(BaseModel):
    total: int
    taxa: list[Taxon]


class Places(BaseModel):
    total: int
    places: list[Place]


class NearbyPlaces(BaseModel):
    standard: list[Place] = Field(description="Countries, counties and other official places")
    community: list[Place] = Field(description="Places drawn by iNaturalist members")


class Projects(BaseModel):
    total: int
    projects: list[Project]


class SimilarSpecies(BaseModel):
    species: list[SpeciesCount] = Field(description="Counts are how often the two were confused")


class SearchResults(BaseModel):
    total: int
    results: list[SearchResult]
