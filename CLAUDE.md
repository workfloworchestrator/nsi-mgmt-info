# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

The **NSI Management Information Service** — a FastAPI + FastUI web service that surfaces and visualizes the information ANA management needs for strategic and engineering decision-making, aggregating data from the NSI-Orchestrator and other ANA-NSI components into overviews and statistics. **`README.md` is the ground truth** for the project's purpose and configuration.

**Naming.** The product and UI brand is **AMISS** (the default `SITE_TITLE` in `amiss/settings.py`). The importable Python package is `amiss` (config file `amiss.env`, `NSI_AMISS_*` settings), while the distribution, console script, Helm chart, container image, GitHub repository, and requester-NSA URN all use **`nsi-mgmt-info`**. Config variable names follow `amiss/settings.py`. The codebase originated from the older **NSI-AuRA** (uRA — ultimate Requester Agent) application, since superseded by nsi-dds-proxy, nsi-aggregator-proxy, and nsi-orchestrator.

## Commands

```bash
# Run all tests (matches CI)
uv run --group dev pytest tests/ -v

# Run a single test file
uv run --group dev pytest tests/sources/test_aggregator.py -v

# Run a specific test
uv run --group dev pytest tests/ -k "spectrum"

# Type checking
uv run --group dev mypy amiss/

# Linting and format check (matches CI)
uv run --group dev ruff check .
uv run --group dev ruff format --check .

# Build wheel
uv build --wheel

# Run locally (requires amiss.env with certificate paths and NSI URLs)
nsi-mgmt-info
```

## Architecture

**App initialization** (`amiss/__init__.py`): Creates the FastAPI app, mounts static files at `/static`, adds the `log_request_time` middleware, registers all routers, injects a small `_BRAND_STYLE` block (teal ANA navbar/background, to match `ana-automation-ui`) into the prebuilt SPA shell, and defines a catch-all `/{path:path}` route that serves FastUI's prebuilt React SPA HTML. There is no database or scheduler — everything is served live per request.

**Live data flow** (`amiss/data.py`, `amiss/sources/`): Routes call `amiss/data.py` (`get_circuits`/`get_circuit_detail`/`get_topologies`/`get_switching_services`/`get_stps`/`get_stp_detail`/`get_sdps`/`get_sdp_detail`/`get_spectrum`/`get_providers`/`get_provider_detail`), which queries the **WFO orchestrator GraphQL** per request (forwarding the caller's OIDC token) and reconciles Topology/SwitchingService/STP/SDP subscriptions against the DDS topology. Accessors that need more than one upstream fetch them **concurrently** (`ThreadPoolExecutor`), so a page's wall-clock ≈ the slowest single fetch. No cache — every page is live. Each accessor returns a `rows`/`error` model, never raising: a fetch failure arrives as `None` from the source, except a credentials refusal, which `query_wfo` raises as `WfoUnauthorizedError` so the pages can word it as `NOT_AUTHORIZED` instead of an outage. Only the WFO leg does this — the DDS/aggregator legs use AMISS's own identity, where a 401/403 is a deployment fault, not something the user can act on.

**Performance.** Each page fetches live; the dominant cost is a **fixed ~400–500 ms per WFO GraphQL request** (independent of payload — responses are a few KB, JSON parse ≈ 0), attributable to per-request OIDC token validation + GraphQL/DB setup at the orchestrator, so one WFO round-trip is the per-page floor. The `log_request_time` middleware in `__init__.py` logs `elapsed_ms` per request at **DEBUG**. See README **Performance** for improvement directions (biggest: cache token validation orchestrator-side; AMISS-side: batch the dashboard's six WFO queries into one aliased request).

**Frontend** (`amiss/frontend/`): FastAPI routers return FastUI JSON component trees, not HTML. The React SPA (served by `prebuilt_html()`) fetches these JSON responses and renders them client-side. Routes are **read-only**: `/` (`home.py`) is a summary **dashboard** that fetches each upstream once, concurrently, and composes its six cards from the shared results via the same pure builders the pages use (no duplicate WFO queries), and ends with a **validation panel** listing failed `validate_*` / system-task processes (`fetch_validation_failures`, deduplicated per check+subscription so a nightly re-run stays one row); `/topology` and `/switching-service` (`inventory.py`) are WFO-vs-DDS reconciliation lists built from **one** router factory, since both products are little more than an id and a name; `/circuits` (`circuits.py`) is a list with five **state tabs** — Activated / Failed / Reserved / Terminated / All (bucketed by `circuit_state_bucket(vc.state)`) — plus a live-refetched detail by subscription id that also shows the aggregator **path** segments and the SDPs crossed (`get_circuit_detail`); `/stp` and `/sdp` are WFO-vs-DDS reconciliation views with server-side `?sort=` and status tabs (`reconcile_tabs`), each with a detail page keyed on subscription id — the STP one lists the circuits terminating on that port and the SDPs it is an end of, the SDP one the circuits crossing it; `/topology` adds a Provider column (`provider_column`, filled by `link_providers`) and, between Lifecycle and Status, a DDS version column (`version_column`), neither of which `/switching-service` has; that version is the publisher's own stamp, shown only when it is a date-time, so it is not a change time (SuPA stamps the generation time, OpenNSA its start); `/spectrum` (`spectrum.py`) ranks the SDPs by reserved capacity and utilisation, linking each to its `/sdp` page rather than a drill-in of its own (the "Unattributed circuits" bucket has no SDP subscription to link to, so it is rendered inline); `/providers` (`providers.py`) lists the peered uPAs and, per provider, the reservations queried live from that uPA in Active / Terminated / All tabs (`reservation_tab`, on the NSI `lifecycleState`); `/healthcheck` rounds it out. Every list table leads with the 8-char subscription id linking to that row's detail page (`_id_column`); rows without a subscription render it as an inert `—`. A source failure renders a warning banner rather than a misleading table,
and every page (the dashboard included) distinguishes *refused credentials* from *unreachable* — the two
look identical on screen but the first is fixed by re-authenticating or a group membership.

**NSI integration** (`amiss/nsi.py`, `amiss/dds.py`, `amiss/sources/`): `nsi.py` is the JSON `GET`/POST helper set (`nsi_util_get_json`, plus the WFO client in `sources/wfo.py`). `sources/wfo.py` queries the WFO GraphQL (`<NSI_AMISS_WFO_URL>/api/graphql`, Bearer token) and maps MDP2P/STP/SDP subscriptions to render DTOs; `sources/dds_topology.py` reads the DDS proxy topology (reusing `amiss/dds.py`, whose endpoint helpers all delegate to `get_dds_proxy_list`) as reconciliation DTOs; `sources/reconcile.py` diffs the two (IN_BOTH / DDS_ONLY / MISSING_IN_DDS), with `reconcile_named` serving both flat id-plus-name products and `normalize_id` matching ids with or without the URN prefix and `?vlan=` suffix; `sources/aggregator.py` fetches circuit paths from the aggregator proxy (`GET /reservations?detail=full` via `nsi_util_get_json`, same mTLS identity as the DDS proxy) and `build_spectrum()` groups circuits under the SDP they cross (subset of touched STPs); `sources/providers.py` fetches the peered uPAs (aggregator `GET /providers`) and one uPA's reservations (`GET /providers/{nsaId}/reservations`, NSA id URL-quoted), both through `aggregator.get_agg_proxy_list`; their DDS NSA documents (`GET /network-service-agents`) come from `dds_topology.fetch_dds_nsas`.

**URN prefix is display-only.** Ids are stored whole (`urn:ogf:network:…`, the DDS ones too), so
`detail_fields()` shows them in full. Table cells derive short forms through `strip_urn` (`amiss/dds.py`)
and `stp_label`, as computed fields; go-to links keep interpolating the raw field.

**Provider reservation links.** A uPA reports only its *child* connection id, so `link_reservations`
matches on the `globalReservationId` instead: the WFO sets one per circuit (`vc.globalReservationId`) and
Safnari copies it into every child reserve. Matching is exact and one-to-many: a path entering the same
uPA twice leaves two reservations with that id, both linked. NSI makes the id optional, so a reservation
without one, or from another requester, stays unlinked; so does one left by `retry_reservation`, which
issues a new id. The WFO only supplies links on this page, so `get_provider_detail` treats its failure as
"no links", not an error; an unreachable uPA leaves `reservations` as `None`, so the provider's details
still render.

**STP links come from two places.** A WFO block that reuses an STP subscription's block reports that
subscription as its `ownerSubscriptionId`: the MDP2P SAPs and SDP members do (`stp_block_for`), so
`CIRCUITS_QUERY` and `SDP_QUERY` ask for it and need no extra fetch. Anything holding only an STP id (an
aggregator path segment, a uPA reservation) joins `fetch_stp_subscriptions` through `stp_subscriptions`,
on the normalised id. An STP in another domain matches neither and renders unlinked. Providers link by
network: `link_providers` matches the aggregator's `networkIds` (kept as a list in the unrendered
`ProviderRow.network_id_list`) against a topology's id or an STP's `network`, in the data layer. Like
the WFO links, a failed providers fetch only drops the link. A `detail_fields` link path's
`{placeholder}` fields are left out of the detail list, so link-target ids need no `exclude`.

**Back follows the browser history** (`BackEvent`), so it returns to whichever page linked to the
detail page; `detail_buttons` adds an `All <list>` button for a page opened from a bookmark, where
history back would leave the app. The `Open in orchestrator` button is an absolute URL, so no
`root_url`.

**Static files packaging**: `pyproject.toml` uses `[tool.setuptools.data-files]` to install static assets to `share/amiss/static/` in the wheel. The Dockerfile sets `STATIC_DIRECTORY=/usr/local/share/amiss/static` to point to the installed location.

## ROOT_PATH design decision

When deployed behind a reverse-proxy portal, the app is served at path prefix `/amiss`. The portal's nginx ingress strips this prefix before forwarding requests.

**Do NOT set `FastAPI(root_path=...)`**. Starlette's `get_route_path()` assumes `scope["path"]` contains `root_path` as a prefix. When the proxy already stripped the prefix, this causes StaticFiles to double-count the mount path (looking up `static/static/file.png`), resulting in 404s.

Instead, `settings.ROOT_PATH` is applied explicitly to every URL the frontend emits, via the
`root_url(path)` helper in `amiss/frontend/util.py`. FastUI's `api_path_strip` expects the browser
path to **keep** the prefix (it strips it only for the API fetch), so a bare `GoToEvent(url="/x")`
would navigate the browser to `/x` and drop the `/amiss`. Everything internal must be prefixed:
- `prebuilt_html(api_root_url=..., api_path_strip=...)` in the catch-all route
- every `GoToEvent(url=...)` (navbar title + links, dashboard cards, tabs, table row/detail links,
  Back buttons) and each navbar/tab `active` matcher
- `sort_form` `submit_url`s and image `src` attributes

`root_url` is a no-op when `ROOT_PATH` is empty (local/dev). External links (e.g. the GitHub footer)
are left absolute.

## Testing

## Validation panel and inventory pages

**Three statuses, one filter.** `VALIDATION_FAILURES_QUERY` filters `lastStatus` on
`failed|inconsistent_data|api_unavailable`, because orchestrator-core treats the latter two as
distinct values that are *subtypes of* failed. Which one a failure gets is counter-intuitive: an
`AssertionError` in an `is_task` workflow (every `validate_*` in nsi-orchestrator) lands in
`inconsistent_data`, `InconsistentDataError` lands in plain `failed` (core compares the class name
against a literal `"InconsistentData"`, which no class matches), and an unreachable proxy also lands
in `failed`. Filtering on `"failed"` alone would therefore miss most of them. The filter language ORs
values split on `|`; `target` is the registered filter field, `workflowTarget` is response-side only.
The connection type is `ProcessTypeConnection`, not `ProcessConnection`.

Rows are deduplicated per `(workflow, subscription)` before rendering. The nightly fan-out re-runs
every validator, so an unrepaired problem would otherwise add a row per night and bury everything
else; `occurrences` carries the count. A system task has no subscription, so the key tolerates a null.

**No id links** on the validation table (which detail page a failure belongs to depends on its
product, and a system task has no subscription) or on the inventory tables (Topology and
SwitchingService have no detail page — the table already shows every field they carry).

**A `DDS only` row is normal**, not an alarm: the DDS is the federated ANA registry carrying every
peer's topology, and subscribing to one is a deliberate act. These pages are inventory.

**Terminated subscriptions are dropped** from the inventory fetches (Topology, SwitchingService, STP,
SDP) and from the validation panel; otherwise a terminated STP whose port left the DDS shows as `not in
DDS`, and one sharing an id with its live successor can win the last-wins index. The inventory queries
filter server-side (`LIVE_FILTER`, `status: "!terminated"`, so history cannot eat the `first: 1000`
page), with a client-side `_live` backstop because the unit tests mock `query_wfo` and never see the
filter string. The validation panel filters client-side only: core has no process filter on
subscription status. Circuits keep theirs — `/circuits` has a Terminated tab.

**The WFO name wins** over the DDS name in `reconcile_named`: it is editable via the modify workflow,
so a divergence is deliberate rather than drift.

**A field in a WFO query must exist in that orchestrator first.** GraphQL rejects the whole query for
an unknown field, so `CIRCUITS_QUERY` asking for `vc { lastError }` against an orchestrator without the
`last_error` migration turns every circuit page and the dashboard card into "unreachable". Deploy the
orchestrator (and run its migration) before an AMISS that queries a new block field.

**Product tags are not derivable from the type name.** The `filterBy: {field: "tag"}` values in
`wfo.py` are whatever the orchestrator's migrations set, and they do not all match the product type:
`TOPOLOGY`, **`SWITCHINGSERVICE`** (no underscore), `STP`, `SDP`, `MDP2P`. A wrong tag is silent —
the query returns an empty page, and the reconciliation renders every DDS entry as `DDS only` with
zero `not in DDS`, which looks like a plausible unsubscribed estate rather than a bug. That exact
asymmetry (N `DDS only`, 0 `not in DDS`) is the signature of a broken WFO-side query, not real drift.
Verify a tag against `select tag from products` rather than assuming; the unit tests mock
`query_wfo`, so they never exercise the tag string.

**Patching accessors**: pages that import an accessor by name are patched on the *page* module
(`patch("amiss.frontend.stp.get_stps")`). `inventory.py` is the exception — its router factory would
capture a directly-passed function at import time, so it calls through the module (`data.get_topologies`)
and its tests patch `amiss.data.<accessor>`. Adding a dashboard fetch also means adding it to
`_DASHBOARD_FETCHES` in `tests/frontend/test_pages.py`, or the unmocked fetch hits the network.

**Every WFO future must be resolved inside the `WfoUnauthorizedError` guard** of `home()` and
`get_circuit_detail`. `data.safe` re-raises a refusal, so a future resolved after the `try` turns a 401
into a 500. The DDS/aggregator futures use AMISS's own identity and cannot raise it.

The test setup in `conftest.py` creates dummy PEM files (`amiss-certificate.pem`, `amiss-private-key.pem`) **before any amiss imports**, because `Settings` validates its `FilePath` fields at import time. Upstreams are mocked per test (`unittest.mock.patch` for units; the `responses` library for the integration stack in `tests/integration/`).

## Versioning

The version is the git tag; never edit it. `pyproject.toml` is `dynamic = ["version"]` with
setuptools-scm, so a tag builds `0.1.1` and any other commit builds `0.1.2.dev<n>+g<sha>`. The
container build has no `.git`, so `container.yml` resolves the version on the runner and passes
`--build-arg VERSION`, which the `Dockerfile` exports as
`SETUPTOOLS_SCM_PRETEND_VERSION_FOR_NSI_MGMT_INFO`. Omitting it fails the build by design. `uv.lock`
records the project as `(dynamic)` and so does not churn per commit.

## Dependency cooldown

`exclude-newer = "8 days"` in `pyproject.toml` and `minimumReleaseAge` in `.github/renovate.json`
must stay equal. uv enforces the cooldown on indirect dependencies, which Renovate cannot. An urgent
fix younger than that needs a temporary `exclude-newer-package = { <pkg> = false }`. Lock file
maintenance sets `minimumReleaseAge` to `null`: it has no release timestamp, so Renovate would keep
`renovate/stability-days` pending forever and never automerge it.

## Code style

- Line length: 120
- Formatting and linting: `ruff format` + `ruff check` (ruff is the single tool — black/isort/flake8 removed)
- Python target: 3.13
- mypy with `pydantic.mypy` plugin, `disallow_untyped_defs = true`
- ruff rules: ANN, ARG, B, C, D, E, F, I, N, PGH, PTH, Q, RET, RUF, S, T, W; tests exempt from ANN/S101/docstring rules via `per-file-ignores`

## Outside contributions

Outside contributions follow `CONTRIBUTING.md`. An agent working for an outside contributor must
not open a pull request, issue or comment without that person's approval.
