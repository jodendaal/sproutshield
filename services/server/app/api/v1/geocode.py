from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.db.models import User
from app.services.geocoding import (
    GeocodingDisabledError,
    GeocodingUnavailableError,
    geocoding_service,
)

router = APIRouter(prefix="/geocode", tags=["geocode"])


class GeocodeResultItem(BaseModel):
    name: str
    display_name: str
    latitude: float
    longitude: float


class GeocodeSearchResponse(BaseModel):
    items: list[GeocodeResultItem]


@router.get("/search", response_model=GeocodeSearchResponse)
def search_locations(
    request: Request,
    q: str = Query(..., min_length=2, max_length=200),
    limit: int = Query(5, ge=1, le=10),
    current_user: User = Depends(get_current_user),
):
    del current_user  # Authenticated parent user required.
    accept_language = request.headers.get("accept-language", "en")
    try:
        results = geocoding_service.search(q, limit=limit, accept_language=accept_language)
    except GeocodingDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Location search is disabled on this server.",
        ) from exc
    except GeocodingUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "Location search service is temporarily unavailable. "
                "You can still click the map or enter coordinates manually."
            ),
        ) from exc

    return GeocodeSearchResponse(
        items=[
            GeocodeResultItem(
                name=item.name,
                display_name=item.display_name,
                latitude=item.latitude,
                longitude=item.longitude,
            )
            for item in results
        ]
    )
