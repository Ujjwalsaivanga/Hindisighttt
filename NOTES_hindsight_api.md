# Hindsight API Verification Notes

Verification executed per `MASTER.md` Section 6 on Python `3.14.7`.

## 1. Installed Package Inspection

Command:
```bash
python3 -c "import hindsight_client as h; print(getattr(h,'__version__','?')); print([n for n in dir(h) if not n.startswith('_')])"
```
Result (source: `installed package` check):
```
ModuleNotFoundError: No module named 'hindsight_client'
```

## 2. Class Signature Inspection

`UNVERIFIED`: `hindsight_client` is not installed in the active Python environment, so `inspect.signature(h.Hindsight)` could not be inspected.

## 3. Package Metadata & CLI Help

Command:
```bash
pip3 show hindsight-client hindsight-api
which hindsight-api
```
Result (source: `pip3 show` / `--help` check):
```
WARNING: Package(s) not found: hindsight-api, hindsight-client
hindsight-api not found
```
- Package name: `UNVERIFIED: hindsight-client` (not installed locally)
- Class name: `UNVERIFIED`
- Constructor args: `UNVERIFIED`
- Method names & signatures: `UNVERIFIED`
- Default port: `UNVERIFIED`

## 4. Environment Variables

- `HINDSIGHT_API_LLM_API_KEY`: referenced in `MASTER.md` Section 6.4; not verified against installed package.
- `HINDSIGHT_BASE_URL`: `UNVERIFIED` (not verified against installed package).

## 5. Official Links

- GitHub: https://github.com/vectorize-io/hindsight
- Docs: https://hindsight.vectorize.io/
- Agent memory overview: https://vectorize.io/what-is-agent-memory

## 6. Implementation Status

Because `hindsight_client` and `hindsight-api` are not installed or verified in this environment, `HindsightBackend` in `wg/adapter.py` raises `NotImplementedError("UNVERIFIED: ...")` for unverified SDK calls, and `get_backend()` defaults to `MockBackend` offline.
