- [ ] `uv run python -m scripts.check` passes completely.
- [ ] The PR carries one of these labels: `breaking-change`, `new-feature`, `enhancement`, `bugfix`, `maintenance`, `documentation`, `dependencies`.
- [ ] Every commit subject follows conventional commits. git-cliff generates `CHANGELOG.md` from them, so do not edit it by hand.

For endpoint changes, all of the following are present:

- [ ] A frozen `Endpoint` row in `src/aioengiebelgium/_endpoints.py` with the complete wire contract.
- [ ] A typed `EngieBeClient` getter.
- [ ] A captured payload with placeholders under `tests/fixtures/`, unless `CONTRIBUTING.md` exempts the endpoint.
- [ ] A Bruno mirror whose request and docs satisfy `scripts.check_bruno_drift`.
- [ ] A conventional commit subject that names the getter.
