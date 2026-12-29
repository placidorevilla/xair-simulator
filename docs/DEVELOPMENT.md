# Development

## Layout

```
src/xairsim/            the package: OSC codec, catalog, state, server, links, nodes, FX, meters, USB stick recorder, persistence
src/xairsim/data/       shipped data: xr18-catalog.yaml (generated, the measured XR18), models.yaml (the console family), nodes.yaml,
                        meters.yaml, factory.yaml
catalog/src/*.yaml      hand-written sources of the catalog (incl. fx_params.yaml, the FX parameter list)
catalog/defaults.yaml   factory value of every known parameter
tools/                  catalog and console tools (not part of the wheel)
tests/                  pytest suite
docs/                   catalog format, verification status, protocol notes, supported consoles (MODELS.md), this file
.github/workflows/      CI and release
```

## Setup and tests

```
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
python -m pytest
```

## Catalog

The generated `src/xairsim/data/xr18-catalog.yaml` is committed; edit the sources (`catalog/src/*.yaml`, `catalog/defaults.yaml`), never the output. See
[CATALOG-FORMAT.md](CATALOG-FORMAT.md#editing-the-sources).

```
python tools/build_catalog.py            # sources -> generated catalog   (--check: fail if it is stale)
python tools/verify_catalog.py           # consistency check against the observed values (also a test)
python tools/verify_catalog.py --markdown > docs/CATALOG-VERIFICATION.md
```

## Tools (repository only, not in the wheel)

| Tool | Purpose |
| --- | --- |
| `tools/xair_cmd.py` | small client: `get`, `set`, `watch`, `info` against a console or the simulator |
| `tools/probe.py` | read-only dump of every catalog path of a real console (`dump`), raw messages (`raw`), write probe for the argument order of node queries (`nodeorder`; a dry run unless told otherwise) |
| `tools/fx_defaults.py` | the factory parameters of every effect type: selects each type in one effect slot, reads `/fx/N/par/01..64`, restores the slot and writes a YAML file; `check` compares it with the catalog (`run`, `check`; `run` WRITES to the console) |
| `tools/scope_probe.py` | which parameters each snapshot scope item recalls: generates two scenes that change every parameter, applies them, recalls with 100+ scopes and reports the differences from `snapscope.py` (`gen`, `run`, `timing`, `report`, `apply`, `log`; it WRITES to the console) |
| `tools/merge_probe.py` | compare a dump with the catalog; `--adopt` writes a scrubbed `catalog/defaults.yaml` |
| `tools/meter_watch.py` | subscribe to a meter stream of a console or the simulator and print the slots that move |

**Never commit captures or dumps taken from a physical console** (packet captures, probe dumps, logs): they contain network
names and keys, addresses and user data. `.gitignore` blocks the usual names. Only scrubbed values go into
`catalog/defaults.yaml`.

## Releasing

CI (`.github/workflows/ci.yml`) runs the tests on Linux, macOS and Windows for every supported Python, checks that the
generated catalog and the verification document are up to date, and builds and smoke-tests the distributions.

1. Update `__version__` in `src/xairsim/__init__.py` and move the `[Unreleased]` notes of `CHANGELOG.md` under the new
   version.
2. Commit, then tag: `git tag v0.1.0 && git push origin main v0.1.0`.
3. `.github/workflows/release.yml` runs on the tag: it checks that the tag matches `__version__`, runs the tests, builds the
   wheel and sdist, publishes to PyPI and creates a GitHub release with the files attached.

One-time setup:

* On PyPI add a *trusted publisher* for the project `xair-simulator` (owner and repository of this repo, workflow
  `release.yml`, environment `pypi`); for the first release use a "pending publisher". No API token is stored anywhere.
* In the GitHub repository create the environment `pypi` (optionally with required reviewers).
* To rehearse a release, run the release workflow manually (*Run workflow*, target `testpypi`); it needs the same kind of
  trusted publisher on test.pypi.org and an environment `testpypi`.

Local check before tagging:

```
python -m build && python -m twine check dist/*
```
