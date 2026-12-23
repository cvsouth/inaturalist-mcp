# iNaturalist MCP Server

An MCP server that gives AI assistants access to iNaturalist's biodiversity data: search observations, explore species, and discover wildlife anywhere in the world.

[![Tests](https://github.com/cvsouth/inaturalist-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/cvsouth/inaturalist-mcp/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)

## Quick start

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). Add this to your MCP client's config:

```json
{
  "mcpServers": {
    "inaturalist": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/cvsouth/inaturalist-mcp", "inaturalist-mcp"]
    }
  }
}
```

Or, with Claude Code:

```bash
claude mcp add inaturalist -- uvx --from git+https://github.com/cvsouth/inaturalist-mcp inaturalist-mcp
```

No API key is needed.

> [!WARNING]
> This server is not on PyPI. The `inaturalist-mcp` package there is a different project by another author, so keep the `--from` part.

## Tools

| Tool | What it does |
|------|-------------|
| `search_observations` | Finds sightings by place, species, date and quality grade |
| `get_species_counts` | Lists the species seen somewhere, most observed first |
| `search_taxa` | Finds species and groups by common or scientific name |
| `get_taxon` | Gets a species' classification, conservation status, summary and photo |
| `search_places` | Finds places by name |
| `get_nearby_places` | Finds the places that cover or lie near a point |
| `search_projects` | Finds projects, such as bioblitzes and regional surveys |
| `get_similar_species` | Lists the species most often confused with one |
| `inaturalist_search` | Searches species, places, projects and people at once |

Every tool only reads. Each describes its arguments to the client, and returns both text and structured data.

Tools that take a place or species name also take an ID. A name is matched to the best-known place or species, and the result says which in `matched_place` and `matched_taxon`.

## Limits

- Requests are held to 60 a minute, as [iNaturalist asks](https://api.inaturalist.org/v1/docs/). It also asks for fewer than 10,000 a day, which this server does not count.
- Observations are iNaturalist members' own work. Check a photo's licence on its observation page before you reuse it.

## Development

```bash
git clone https://github.com/cvsouth/inaturalist-mcp.git
cd inaturalist-mcp
uv run pytest           # offline tests
uv run pytest -m live   # calls the real API
```

## License

MIT
