"""The installation's theme (ADR 0018), also for the sign-in page: open, it names
nothing but one of four themes."""

from fastapi import APIRouter
from pydantic import BaseModel

from nexus3d.api.context import ContextDep
from nexus3d.config import Theme
from nexus3d.preferences import store

router = APIRouter(prefix="/appearance", tags=["appearance"])


class Appearance(BaseModel):
    theme_default: Theme | None
    """None: Neon night (a light system preference only suggests a light theme)."""


@router.get("", operation_id="getAppearance")
def get_appearance(context: ContextDep) -> Appearance:
    with context.session_factory() as session:
        return Appearance(theme_default=store.load(session).theme_default)
