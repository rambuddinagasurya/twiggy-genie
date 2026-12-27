# Architecture

    Browser (static/index.html) -> app.py (REST, chat stream) -> agent.py -> /mcp -> mcp_server.py -> ordering.py rules -> SQLite (store.py)
    External MCP client ----------------------------------------------> /mcp

## Why the confirmation id lives in code
A prompt can be overridden by text the model reads. `place_order` checks in code that the id exists, belongs to the user, has not expired (5 min), is unused, and matches the current cart and prices.

## Asking versus acting
The model asks one clarifying question when a request is ambiguous (system prompt). Placing an order is not its call: in Genie, `gate()` allows it only when the preview came from the previous turn and the user's message is a yes. Above Rs 2000 the message must include the total.

## Guardrails
Diet and allergen rules read structured fields only, never descriptions. Unknown allergen data is refused for users with allergies.

## Limit
An outside MCP client controls its own conversation, so the server cannot prove a human said yes there. It can only prove that a preview happened.
