from fastapi import APIRouter

from app.api.routes import (
    analytics,
    auth,
    categories,
    health,
    jobs,
    lost_sales,
    products,
    purchase_orders,
    sales,
    settings,
    simulation,
    suppliers,
    users,
)
from app.schemas.common import ErrorResponse

_errors = {
    code: {"model": ErrorResponse, "description": desc}
    for code, desc in {
        400: "Bad request",
        401: "Not authenticated",
        403: "Not allowed for your role",
        404: "Not found",
        409: "Conflict",
        422: "Validation error",
    }.items()
}

api_router = APIRouter(prefix="/api", responses=_errors)
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(categories.router)
api_router.include_router(suppliers.router)
api_router.include_router(products.router)
api_router.include_router(simulation.router)
api_router.include_router(jobs.router)
api_router.include_router(settings.router)
api_router.include_router(sales.router)
api_router.include_router(lost_sales.router)
api_router.include_router(purchase_orders.router)
api_router.include_router(analytics.router)
