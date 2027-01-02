"""HTTP API router aggregator.

Domain endpoints are organized into focused modules under ``agent_fleet.api`` and
included here so ``main.py`` and existing imports/monkeypatches remain unchanged.
"""

from __future__ import annotations

from fastapi import APIRouter

from agent_fleet.api._shared import (  # noqa: F401
    STALE_GRACE,
    _age,
    _config_summary,
    _inst_detail,
    _iso,
    _quota_summary,
    _rt_summary,
    _stale,
    _utcnow,
    _visible,
)
from agent_fleet.api.fleet_view_routes import (  # noqa: F401
    _matrix_cell,
    _semver_key,
    router as fleet_view_router,
)
from agent_fleet.api.inventory_routes import (  # noqa: F401
    HostCreatePayload,
    HostUpdatePayload,
    InventoryContentPayload,
    router as inventory_router,
)
from agent_fleet.api.machine_routes import router as machine_router
from agent_fleet.api.quota_routes import (  # noqa: F401
    QuotaAccountCreate,
    router as quota_router,
)
from agent_fleet.api.scan_routes import (  # noqa: F401
    ScanRequest,
    router as scan_router,
)
from agent_fleet.api.session_routes import router as session_router
from agent_fleet.api.system_routes import (  # noqa: F401
    NotificationConfigUpdate,
    TestWebhookRequest,
    router as system_router,
)
from agent_fleet.api.upgrade_routes import (  # noqa: F401
    BatchUpgradeRequest,
    router as upgrade_router,
)
from agent_fleet.services import persist as _persist  # noqa: F401
from agent_fleet.settings import ROOT, get_settings  # noqa: F401

router = APIRouter()
router.include_router(system_router)
router.include_router(machine_router)
router.include_router(inventory_router)
router.include_router(fleet_view_router)
router.include_router(quota_router)
router.include_router(upgrade_router)
router.include_router(scan_router)
router.include_router(session_router)
