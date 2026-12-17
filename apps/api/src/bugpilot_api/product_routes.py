"""Product knowledge: what the app is and does, where that is known from, and what people correct."""
from typing import Annotated, Literal

from bugpilot_core import product_store
from bugpilot_core.contracts import StrictModel
from bugpilot_core.database import ProductFact
from bugpilot_core.product_store import Correction, FactDetail, ProductView
from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from bugpilot_api import main as api
from bugpilot_api.main import Auth

router = APIRouter()


class FactInput(StrictModel):
    # The kinds that a person can know without evidence from a run.
    kind: Literal["purpose", "persona", "role", "feature", "entity", "rule"]
    name: Annotated[str, Field(min_length=2, max_length=1000)]
    note: Annotated[str, Field(max_length=2000)] = ""


class FactChange(StrictModel):
    name: Annotated[str | None, Field(min_length=2, max_length=1000)] = None
    status: Literal["approved", "disputed", "stale"] | None = None
    note: Annotated[str | None, Field(max_length=2000)] = None
    hidden: bool | None = None
    # The version that was on the screen. Refused when somebody changed it meanwhile.
    version: int


def owned_fact(session, who: Auth, project_id: str, fact_id: str) -> ProductFact:
    project = api.owned_project(session, who, project_id)
    row = session.get(ProductFact, fact_id, with_for_update=True)
    if row is None or row.project_id != project.id:
        raise HTTPException(404, "Not found")
    return row


@router.get("/projects/{project_id}/product", response_model=ProductView)
def product(project_id: str, who: Auth, hidden: bool = False):
    """All claims. They are derived again first when one of their sources changed."""
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        product_store.refresh(session, project)
        return product_store.view(session, project, hidden)


@router.get("/projects/{project_id}/product/export", response_class=Response,
            responses={200: {"content": {"application/json": {}}}})
def export_product(project_id: str, who: Auth):
    """Everything with its versions, as one file."""
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        product_store.refresh(session, project)
        seen = product_store.view(session, project, hidden=True)
        return Response(
            seen.model_dump_json(indent=2), media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="product-knowledge.json"'})


@router.get("/projects/{project_id}/product/{fact_id}", response_model=FactDetail)
def product_fact(project_id: str, fact_id: str, who: Auth):
    with api.store.session() as session:
        return product_store.detail(owned_fact(session, who, project_id, fact_id))


@router.post("/projects/{project_id}/product", response_model=FactDetail, status_code=201)
def add_fact(project_id: str, body: FactInput, who: Auth):
    with api.store.session.begin() as session:
        project = api.owned_project(session, who, project_id)
        row = product_store.add(session, project.id, body.kind, body.name.strip(), body.note.strip(),
                                who.actor)
        seen = product_store.detail(row)
    api.store.audit(who.actor, "product.add", seen.id)
    return seen


@router.patch("/projects/{project_id}/product/{fact_id}", response_model=FactDetail)
def correct_fact(project_id: str, fact_id: str, body: FactChange, who: Auth):
    with api.store.session.begin() as session:
        row = owned_fact(session, who, project_id, fact_id)
        if row.version != body.version:
            raise HTTPException(409, "Somebody changed this meanwhile. Open it again")
        product_store.correct(
            row, Correction.model_validate(body.model_dump(exclude={"version"})), who.actor)
        seen = product_store.detail(row)
    api.store.audit(who.actor, "product.correct", fact_id)
    return seen


@router.delete("/projects/{project_id}/product/{fact_id}", status_code=204)
def delete_fact(project_id: str, fact_id: str, who: Auth):
    """Only what a person typed in. A derived claim would come back, so it can be hidden instead."""
    with api.store.session.begin() as session:
        row = owned_fact(session, who, project_id, fact_id)
        if row.origin != "person":
            raise HTTPException(409, "It comes from a source. Hide it instead")
        session.delete(row)
    api.store.audit(who.actor, "product.delete", fact_id)
