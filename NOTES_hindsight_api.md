# Hindsight API Verification Notes

Verified against `hindsight-client` installed in Python `3.14.7` per `MASTER_V2.md` Section 6.

## Verification Fact Table

| Fact | Value | Source |
|---|---|---|
| Package install (`python3 -m pip install --quiet hindsight-client`) | Exit code `0`, installed `hindsight-client==1.3.2` | `pip3 show hindsight-client` |
| Python import & exports | `Hindsight`, `RetainResponse`, `RecallResponse`, `RecallResult`, `ReflectResponse`, `VersionResponse`, `BankProfileResponse`, `DispositionTraits`, `ListMemoryUnitsResponse`, `ReflectFact` | `installed package` (`dir(hindsight_client)`) |
| `Hindsight.__init__` signature | `(base_url: str, api_key: str \| None = None, timeout: float = 300.0, user_agent: str \| None = None, max_attempts: int = 3)` | `installed package` (`inspect.signature(h.Hindsight)`) |
| `Hindsight.retain` signature | `(self, bank_id: str, content: str \| list[dict[str, Any]], timestamp: datetime \| str \| None = None, context: str \| None = None, document_id: str \| None = None, metadata: dict[str, str] \| None = None, entities: list[dict[str, str]] \| None = None, resolve_entities: bool \| None = None, tags: list[str] \| None = None, update_mode: str \| None = None, retain_async: bool = False, operation_id: str \| None = None, observation_scopes: ... = None, strategy: str \| None = None) -> RetainResponse` | `installed package` (`inspect.signature(h.Hindsight.retain)`) |
| `Hindsight.recall` signature | `(self, bank_id: str, query: str, types: list[str] \| None = None, max_tokens: int = 4096, budget: str = 'mid', trace: bool = False, ..., tags: list[str] \| None = None, tags_match: Literal['any', 'all', 'any_strict', 'all_strict', 'exact'] = 'any', ...) -> RecallResponse` | `installed package` (`inspect.signature(h.Hindsight.recall)`) |
| `Hindsight.reflect` signature | `(self, bank_id: str, query: str, budget: str = 'low', context: str \| None = None, max_tokens: int \| None = None, response_schema: dict[str, Any] \| None = None, tags: list[str] \| None = None, tags_match: Literal['any', 'all', 'any_strict', 'all_strict', 'exact'] = 'any', ...) -> ReflectResponse` | `installed package` (`inspect.signature(h.Hindsight.reflect)`) |
| `Hindsight.get_version` | `(self) -> VersionResponse` (`api_version`, `features`); uses `MonitoringApi.get_version` | `installed package` (`hindsight_client.py:511-522`) |
| `Hindsight.close` | Sync close for underlying `ApiClient` / `aiohttp` session | `installed package` (`hindsight_client.py:494-505`) |
| `RetainResponse` fields | `success`, `bank_id`, `items_count`, `var_async`, `operation_id`, `operation_ids`, `usage` | `installed package` (`RetainResponse.model_fields`) |
| `RecallResponse` / `RecallResult` fields | `RecallResponse.results: list[RecallResult]`; `RecallResult` has `id`, `text`, `type`, `entities`, `context`, `document_id`, `metadata: dict[str, str] \| None`, `tags: list[str] \| None`, `scores` | `installed package` (`RecallResponse.model_fields`, `RecallResult.model_fields`) |
| `ReflectResponse` fields | `text: str`, `based_on`, `structured_output`, `structured_output_error`, `usage`, `trace` | `installed package` (`ReflectResponse.model_fields`) |
| Example base URL in client docstring | `http://localhost:8888` | `installed package` (`hindsight_client.py:272`) |
| Environment variables inside `hindsight_client` | None read directly by client; `base_url` and `api_key` are constructor args (`grep` matched no `os.environ` calls) | `installed package` (`grep` on `site-packages/hindsight_client`) |
| `hindsight-api` server CLI & default port | `UNVERIFIED: hindsight-api CLI not installed locally (which hindsight-api exited 1)` | `--help` / `which hindsight-api` check |

## Raw Verification Captures

```text
$ python3 -m pip install --quiet hindsight-client
PIP_EXIT=0

$ python3 -c "import inspect, hindsight_client as h; print('Hindsight:', inspect.signature(h.Hindsight)); print('retain:', inspect.signature(h.Hindsight.retain)); print('recall:', inspect.signature(h.Hindsight.recall)); print('reflect:', inspect.signature(h.Hindsight.reflect))"
Hindsight: (base_url: str, api_key: str | None = None, timeout: float = 300.0, user_agent: str | None = None, max_attempts: int = 3)
retain: (self, bank_id: str, content: str | list[dict[str, Any]], ..., context: str | None = None, document_id: str | None = None, metadata: dict[str, str] | None = None, ..., tags: list[str] | None = None, ...) -> RetainResponse
recall: (self, bank_id: str, query: str, ..., budget: str = 'mid', ..., tags: list[str] | None = None, tags_match: Literal['any', 'all', 'any_strict', 'all_strict', 'exact'] = 'any', ...) -> RecallResponse
reflect: (self, bank_id: str, query: str, budget: str = 'low', context: str | None = None, ..., tags: list[str] | None = None, ...) -> ReflectResponse

$ which hindsight-api && hindsight-api --help
hindsight-api not found
```

## Official Links

- GitHub: https://github.com/vectorize-io/hindsight
- Docs: https://hindsight.vectorize.io/
- Agent memory overview: https://vectorize.io/what-is-agent-memory
