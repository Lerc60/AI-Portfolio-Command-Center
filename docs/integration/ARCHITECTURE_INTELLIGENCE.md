# MCP Auditor: Architecture Intelligence and the Repository Health view

> **v0.5.0:** module importance scores, dependency hubs, the Architecture Health Score and stored insights are documented in `ARCHITECTURE_INTELLIGENCE_v0.5.0.md`. The Repository Health findings below are unchanged and still computed on demand.

Architecture Intelligence computes health findings from the inventory already stored by the Architecture Inventory Engine:
- `architecture_modules`
- `module_relationships`
- `entry_points`

It never reads repository files and never re-scans. It writes nothing to the database and calls no model. The scanner and the inventory engine are unchanged.

## Files
**Created**
- `projects/mcp_auditor/architecture_intelligence.py`:
  - `analyze_inventory()`: a pure function with no I/O.
  - `strongly_connected_components()`: iterative Tarjan's algorithm.
  - `violated_rule()` and the `LAYER_RULES` table.
  - The `ArchitectureIntelligence` reader class.
- `tests/test_architecture_intelligence.py`: 23 tests.
- `docs/integration/ARCHITECTURE_INTELLIGENCE.md`: this note.

**Modified**
- `projects/mcp_auditor/architecture_models.py`: added `ModuleConnectivity`, `LayerViolation`, `CircularDependency`, `OrphanedModule`, `HealthCheck` and `RepositoryHealth`.
- `projects/mcp_auditor/repository_service.py`: added `get_repository_health(repository_id, limit=10)`.
- `streamlit_pages/mcp_auditor.py`: new **Repository Health** tab.
- `tests/test_dependency_analyzer.py` and `tests/test_architecture_inventory.py`: the expected tab list includes the new tab.

**Unchanged**
- No database changes.
- No version bump; the app stays at 0.4.0.

## Findings
Only `imports` relationships between stored modules form the graph.

| Finding | Definition |
|---|---|
| Top connected modules | Largest fan-in + fan-out (distinct modules), with ties broken by fan-in, then name. Top 10. |
| Most imported modules | Largest fan-in. Top 10. |
| Layer violations | An import whose source and target layers match a rule in `LAYER_RULES`; the first matching rule is reported. |
| Circular dependencies | Strongly connected components of two or more modules, largest first. |
| Orphaned modules | Python/JS/TS/React modules with no internal import in either direction and no incoming `references`. Tests, entry points and package `__init__.py` files are excluded. |

The layer rules (Tests may import anything; Infrastructure may import anything except Tests):

| Source layers | Must not import | Rule |
|---|---|---|
| Any layer except Tests | Tests | Production code must not import test modules |
| Backend, AI, Database, Configuration, Documentation | Frontend | Only the frontend and tooling may import frontend modules |
| Frontend, Backend, AI, Database, Configuration | Infrastructure | Application code must not import infrastructure scripts |
| Database | Backend, AI | The database layer must not import application layers |
| Configuration | Backend, AI, Database | Configuration must not import application or database layers |

Orphans are defined strictly (no imports in either direction). This is deliberate: `app.py` loads its pages with `importlib`, so "never imported" alone would flag every page.

## Repository Health view
- **Metrics:** Modules, Internal Imports, Layer Violations, Cycles and Orphans.
- **Checks:** a pass or warn banner for each of the three checks.
- **Top connected modules:** a Plotly horizontal bar chart of fan-in and fan-out, plus a table.
- **Tables:** most imported modules, layer violations (with the rule), circular dependencies (with members) and orphaned modules.

## Verification
- **Tests:** 141 passed (118 existing + 23 new). One test confirms that computing health leaves every inventory and scanner table unchanged.
- **This project:**
  - 107 modules and 124 imports.
  - All three checks pass.
- **The scanned Flask checkout:**
  - 123 modules and 176 imports.
  - 2 layer violations.
  - 1 cycle of 20 `src.flask.*` modules (Flask's known internal import cycle).
  - 2 orphans: `docs/conf.py` and `examples/celery/make_celery.py`.
  - The view renders in the running app.

## Known limitations
- **Imports that never run at runtime are counted.** The inventory does not record whether an import is guarded by `if TYPE_CHECKING:` or nested in a function. For example, Flask's `src/flask/config.py` imports `.sansio.app` only for type checking, yet it is reported as a Configuration → Backend violation and is part of the cycle.
- **Layer rules are fixed in code.** There is no per-repository configuration, and the results inherit any misclassification from the inventory's path rules.
- **Edges are unweighted.** The inventory stores each relationship once, so connectivity counts distinct modules, not import statements.
- **No exact cycle paths.** Cycles are reported as member sets, not as ordered paths.
- **Dynamic loading is invisible.** Modules loaded only via `importlib` with no other imports would still be flagged as orphans.
- **Findings are not stored.** They are computed on demand and there is no history over time.
