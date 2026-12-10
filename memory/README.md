# CoS memory

Plain markdown, versioned in Git. You edit it; the agent reads it and appends to `logbook/`.

| Folder | Loaded | Purpose |
|---|---|---|
| `core/` | Every run (system prompt) | Priorities, company facts, how you like to work. **Keep short (< 12k chars).** |
| `knowledge/` | On demand (`memory_search`) | Clients, products, people, tenders, infrastructure |
| `logbook/` | On demand | Append-only notes the agent writes: decisions, follow-ups, facts, lessons |

Rules:
- No secrets, passwords or tokens here, ever.
- No employer data: this memory is AFRISINC-only.
- Review `logbook/` weekly; promote lasting facts into `core/` or `knowledge/`.
