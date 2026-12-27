# Twiggy Genie

Food ordering for AI assistants: a commerce backend, an MCP server with 8 tools, and Genie, a web chat agent that uses those same tools.

## Run
    pip install -r requirements.txt
    LLM_API_KEY=<groq key> uvicorn app:app --port 8000

Open http://localhost:8000. `LLM_BASE_URL` and `LLM_MODEL` select another OpenAI-compatible provider. Without a key, everything except the chat works.

## Test token and MCP
    curl -X POST <host>/api/eval/token -H 'Content-Type: application/json' \
      -d '{"diet":"veg","allergens":["peanut"],"city":"Hyderabad","budget":500}'

MCP endpoint: `<host>/mcp` (Streamable HTTP), header `Authorization: Bearer <token>`.
With MCP Inspector: `npx @modelcontextprotocol/inspector`, choose Streamable HTTP, enter the URL and header.

Tools: search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order, cancel_order.

## Data
`data/` holds the Twiggy Genie dataset (120 restaurants, 3,000 dishes). `/health` shows what is loaded.

## Tests
    pytest

## Evals
    python evals/run.py <server url>

Writes `evals/results.md` (task success, violations, tool calls, latency, tokens, cost). Not run with a real model yet.

## Known limits
- SQLite on a free host is wiped on redeploy or restart; confirmation ids and chat history are in memory.
- One server process only.
- ETA uses the city centre and 4 minutes per km. `is_open` decides whether a restaurant takes orders; `open_hours` is not enforced.
- Allergen and diet checks rely on the structured fields in the data.
