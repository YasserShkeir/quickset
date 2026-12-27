# Contributing

Thank you for looking. Bug reports, routes that quickset refuses, and cases
where Django writes different SQL for different values are all welcome.

## The rule

A request gets the same status, the same content type and the same bytes from
every tier. A change that could break this needs a test that would catch it.
When quickset cannot show that a route keeps its answer, it must refuse the
route and say why.

A lookup that is not in `CHECKED_LOOKUPS` (`src/quickset/watch.py`) goes there
only when `tests/test_lookups.py` compares it with Django.

## Setting up

Everything runs in Docker. Nothing is installed on the host.

```bash
make build     # once: builds the image (a few minutes)
make test      # every test, on the oldest django-bolt that is supported and on the newest that is tested
make lint      # ruff, the format check, mypy, cargo fmt and clippy
make format    # format the Python and the Rust code
```

[docs/TESTING.md](docs/TESTING.md) describes the environment and what is tested.
[docs/DESIGN.md](docs/DESIGN.md) explains how it works and why each check exists.

## Tests

- The main test is parity: `tests/routes.py` declares each route once, and
  `tests/test_parity.py` sends every request to all three tiers. A new kind of
  route or parameter goes there first.
- Do not weaken a test to make it pass. If a test is wrong, say why in the
  pull request.
- A new column type or parameter type for the native executor needs a property
  test against msgspec, as the existing ones have.

## Pull requests

- One change in each pull request, with `make test` and `make lint` passing.
- Add a line to `CHANGELOG.md` under "Unreleased" for anything a user can notice.
- If the change alters the route specification that `src/quickset/native.py`
  writes and `native/src/spec.rs` reads, raise `SPEC_VERSION` in both files.
- If the change follows a new release of django-bolt, update its version in
  `docker/Dockerfile` and `.github/workflows/ci.yml`, the commit of that release
  in `native/Cargo.toml` and `.github/workflows/ci.yml`, and `docs/TESTING.md`,
  together. Then build the image again with `make build`.
