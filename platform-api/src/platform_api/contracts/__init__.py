import json
import shutil
from pathlib import Path

from platform_api.app import create_app
from platform_api.contracts.ai_usage_stories import ai_usage_fixtures
from platform_api.contracts.cards_stories import card_fixtures
from platform_api.contracts.change_stories import change_fixtures
from platform_api.contracts.decision_card_stories import decision_card_fixtures, since_approved_page
from platform_api.contracts.decisions_stories import decisions_fixtures
from platform_api.contracts.drafted_stories import drafted_fixtures
from platform_api.contracts.explain_stories import explain_fixtures
from platform_api.contracts.home_stories import home_fixtures
from platform_api.contracts.lifecycle_stories import lifecycle_fixtures
from platform_api.contracts.live_check_stories import live_check_fixtures
from platform_api.contracts.n8n_access_stories import n8n_access_fixtures
from platform_api.contracts.n8n_wait_stories import n8n_wait_fixtures
from platform_api.contracts.people_stories import people_fixtures
from platform_api.contracts.planner_stories import planner_fixtures
from platform_api.contracts.settings_stories import settings_fixtures
from platform_api.contracts.stories import fixtures
from platform_api.contracts.watchlist_run import watchlist_run_fixtures
from platform_api.contracts.watchlist_stories import watchlist_fixtures
from platform_api.contracts.what_changed_stories import what_changed_fixtures
from platform_api.monitoring.events import activity_event_adapter
from platform_api.orchestration.platform_addresses import BLOCKED
from platform_api.wire import WireModel

GENERATOR_ENV = {
    "AUTH_MODE": "dev",
    "PUBLIC_BASE_URL": "http://localhost:8000",
    "DATABASE_URL_BUILDER": "postgresql://wab_builder:x@localhost/platform",
    "DATABASE_URL_ORCHESTRATION": "postgresql://wab_orchestration:x@localhost/platform",
    "DATABASE_URL_MONITORING": "postgresql://wab_monitoring:x@localhost/platform",
    "AGENT_RUNTIME_URL": "http://agent-runtime:8100",
    "AGENT_API_KEY": "generator",
    "N8N_BASE_URL": "http://n8n:5678",
    "STEP_KEY": "generator",
    "PLATFORM_INTERNAL_URL": "http://platform-api:8000",
    "CALLBACK_SIGNING_KEY": "generator",
}
OWNED_FIXTURE_DIRS = (
    "runs",
    "views",
    "approvals",
    "builder",
    "internal",
    "stubs",
    "troubleshooting",
    "settings",
    "watchlist",
    "cards",
    "people",
    "planner",
    "decision-cards",
)


def _dump(value: WireModel | list[WireModel]) -> object:
    if isinstance(value, list):
        return [item.model_dump(mode="json") for item in value]
    return value.model_dump(mode="json")


def _write_json(path: Path, value: object, sort_keys: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=sort_keys) + "\n")


def write_all(root: Path) -> list[Path]:
    written: list[Path] = []
    openapi = root / "openapi.json"
    _write_json(openapi, create_app(GENERATOR_ENV).openapi(), sort_keys=True)
    written.append(openapi)
    schema = root / "activity-event.schema.json"
    _write_json(schema, activity_event_adapter.json_schema(), sort_keys=True)
    written.append(schema)
    ranges = root / "blocked-address-ranges.json"
    _write_json(ranges, sorted(str(network) for network in BLOCKED))
    written.append(ranges)
    fixture_root = root / "fixtures"
    for name in OWNED_FIXTURE_DIRS:
        shutil.rmtree(fixture_root / name, ignore_errors=True)
    for relative, value in {
        **fixtures(),
        **n8n_wait_fixtures(),
        **live_check_fixtures(),
        **settings_fixtures(),
        **ai_usage_fixtures(),
        **watchlist_fixtures(),
        **watchlist_run_fixtures(),
        **card_fixtures(),
        **lifecycle_fixtures(),
        **people_fixtures(),
        **n8n_access_fixtures(),
        **home_fixtures(),
        **decisions_fixtures(),
        **explain_fixtures(),
        **drafted_fixtures(),
        **change_fixtures(),
        **decision_card_fixtures(),
        "builder/deploy-approval.since-approved.json": since_approved_page(),
        **what_changed_fixtures(),
        **planner_fixtures(root),
    }.items():
        path = fixture_root / relative
        _write_json(path, _dump(value))
        written.append(path)
    return written
