# Nexus3d

> **Status: pre-alpha.** Nothing here is usable yet. Interfaces, data model and
> configuration will change without notice.

Nexus3d is a self-hosted operations console for people who run more than one
server. It shows your infrastructure (hosts, containers, websites, databases,
proxies) as an interactive 3D topology with a full 2D view, and explains
incidents with a **strictly read-only**, evidence-based diagnosis workflow.

- **See dependencies, not just dashboards.** Which website depends on which
  proxy, container and database, and what is affected when one of them fails.
- **Investigate, with evidence.** Ask "why is my website down?" and get a
  report in which every factual statement links to the collected evidence
  (source, timestamp, resource). If the data is not conclusive, the report
  says so.
- **Read-only by construction.** Diagnosis tools are an explicit allowlist of
  typed read operations. Enforcement lives in code, credentials and tests,
  not in a prompt.
- **Your choice of AI.** Run without any LLM (deterministic report), with the
  Anthropic API, or with a local model through an OpenAI-compatible endpoint
  (Ollama, LM Studio, vLLM).

## Quickstart

```sh
docker compose up -d --build   # then open http://127.0.0.1:8000
```

Create the first account; a setup assistant then asks what to watch (websites,
Docker hosts), whether to keep the demo and which AI assistant to use, if any. Details
and other platforms: [docs/quickstart.md](docs/quickstart.md).

## Development

Requirements: Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 22
with pnpm 10.

```sh
make setup   # install backend and frontend dependencies
make dev     # backend on http://127.0.0.1:8000, frontend on http://127.0.0.1:5173
make check   # all linters, type checks and tests
```

On first start, open the console within 15 minutes to create the first account;
later, use the one-time setup token from the backend log. Settings made in the
console can also be fixed through environment variables (see
[`.env.example`](.env.example)).

### AI assistant (optional)

Investigations work without any AI: the rule-based report cites every finding and
nothing leaves your server. To let a model write the report, set
`NEXUS3D_LLM_PROVIDER` (`anthropic` or `openai-compatible` for local models such as
Ollama) and its key, URL and model, see [`.env.example`](.env.example). The console
shows what is sent where before you start an investigation. The model only reads
through the same allowlisted tools, and its report goes through the same citation
check ([ADR 0012](docs/adr/0012-ai-assistant.md)). `make eval-llm` measures it on the
golden scenarios (this calls the provider's API and costs money).

See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow, and
[`docs/adr/`](docs/adr/) for architecture decisions.

## Security

Please do not report vulnerabilities in public issues. See
[SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE)
