from fastapi import APIRouter
from app.api.v1.endpoints import auth, users, agents, meters, readings, assignments, approvals, regions, files, reports

from app.api.v1.endpoints import self_readings, configurations, account_access, rbac
from app.config import settings

api_router = APIRouter()

# Include all endpoint routers
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(account_access.router, prefix="/auth", tags=["Account lifecycle"])
api_router.include_router(users.router, prefix="/users", tags=["Users"])
api_router.include_router(agents.router, prefix="/field-staff", tags=["Field staff"])
# Compatibility for deployed clients. Both paths use exactly the same handlers and permissions.
api_router.include_router(agents.router, prefix="/agents", include_in_schema=False)
api_router.include_router(meters.router, prefix="/meters", tags=["Meters"])
api_router.include_router(readings.router, prefix="/readings", tags=["Meter Readings"])
api_router.include_router(assignments.router, prefix="/assignments", tags=["Assignments"])
if settings.enable_archived_approvals:
    api_router.include_router(approvals.router, prefix="/approvals", tags=["Approvals"])
api_router.include_router(regions.router, prefix="/regions", tags=["Regions"])
api_router.include_router(files.router, prefix="/files", tags=["File Management"])
api_router.include_router(reports.router, prefix="/reports", tags=["Reports"])

if settings.enable_autolectura:
    api_router.include_router(self_readings.router, prefix="/autolectura", tags=["Autolectura"])

api_router.include_router(configurations.router, prefix="/configurations", tags=["Configurations"])
api_router.include_router(rbac.roles_router, prefix="/roles", tags=["RBAC"])
api_router.include_router(rbac.permissions_router, prefix="/permissions", tags=["RBAC"])
