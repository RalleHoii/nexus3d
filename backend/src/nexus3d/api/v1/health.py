from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from nexus3d import __version__

router = APIRouter(tags=["system"])


class Health(BaseModel):
    status: Literal["ok"]
    version: str


@router.get("/health", operation_id="getHealth")
def get_health() -> Health:
    return Health(status="ok", version=__version__)
