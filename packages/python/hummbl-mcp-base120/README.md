# hummbl-mcp-base120

MCP server exposing the HUMMBL Base120 mental models engine.

## Tools

- `base120_get` — look up an operator by code
- `base120_select` — rank operators by keyword overlap with their names and definitions
- `base120_list` — list operators, optionally filtered by family
- `base120_families` — return the 6 canonical family codes
- `base120_prompt` — generate a system prompt for an operator + problem
- `base120_record` — record an operator application as a governance artifact

## Choosing an operator

Use `base120_get` when you know the code. For a problem description, call
`base120_select` with a string `problem` and an optional integer `n` from 1 to 120.
The default returns five rows, including zero scores. Set `matches_only` to
`true` to omit zero scores and receive `[]` when nothing matches.

For example, `{"problem": "failure analysis", "n": 1, "matches_only": true}`
returns one row with `"tied": true` because two operators cover both keywords.
Increase `n` to see the alternatives. Only rows sharing the highest score
carry this flag. An exact name comes first in a tie, ignoring case and
extra whitespace. A score of 1.0 means every query keyword matched.

**Compatibility.** Earlier versions flagged ties only when the entire
returned list had the same score and contained at least two rows. Clients
using the source version should check each row for `tied` and use `score`
to distinguish a shared positive match from a list of zeroes.

## Install from source

From the root of a checkout of
[hummbl-io/oss](https://github.com/hummbl-io/oss):

```bash
python -m pip install ./packages/python/hummbl-mcp-base120
```

## Run

```bash
hummbl-mcp-base120
```

Or via stdio JSON-RPC:

```bash
python -m base120_mcp_server
```

## Dependencies

- `base120>=2.0.0` (from PyPI)

## License

MIT OR Apache-2.0, at your option. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
