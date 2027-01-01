# Changelog

## 1.3.0

- First release built from the public `hummbl-io/oss` repository.
- The package is offered under MIT OR Apache-2.0, at your option. Earlier versions were
  Apache-2.0 only.
- Installs 3 direct dependencies, with no known vulnerabilities at release preparation.
- Adds `mcpName` (`io.github.hummbl-io/mcp-server`) and `server.json` for the MCP Registry.
- Runs over stdio only. The same tools, resources and prompts are available as in 1.2.1.
  The files for the hosted HTTP service are no longer in the package.
- The guided workflows now name the right models. In 1.2.1, 28 of the 36 model names in
  the workflow questions did not match Base120, for example "DE1: Modular Decomposition"
  instead of "Root Cause Analysis (5 Whys)". Some questions and guidance were rewritten to
  fit the right model.
- `start_workflow` and `continue_workflow` also return the name and definition of each
  suggested model.
- `start_workflow` returns a new session id when you do not pass one. It used to return
  `stateless`.
- Model definitions match the published Base120 catalog.

## 1.2.1 and earlier

- Published from a private repository.
