from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from src.repositories.weighing import (
    get_weighing_batch, list_weighing_batches, register_batch, submit_readings,
)
from src.schemas.weighing import Submission, WeighingBatchCreate
from src.security.access import Actor, actor, can_write


router = APIRouter(prefix="/api/weighing-batches", tags=["weighing"])


@router.post("", status_code=201)
def register(body: WeighingBatchCreate, current: Actor = Depends(can_write)):
    created = register_batch(
        body.code, body.trays, body.minimum_loss_per_mille, body.maximum_loss_per_mille, current.email,
    )
    if created is None:
        raise HTTPException(409, "Weighing batch code already exists")
    return created


@router.get("", dependencies=[Depends(actor)])
def index(limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return {"items": list_weighing_batches(limit, offset), "limit": limit, "offset": offset}


@router.get("/{batch_id}", dependencies=[Depends(actor)])
def detail(batch_id: UUID):
    value = get_weighing_batch(str(batch_id))
    if value is None:
        raise HTTPException(404, "Weighing batch not found")
    return value


@router.post("/{batch_id}/submissions")
def submit(batch_id: UUID, body: Submission, current: Actor = Depends(can_write)):
    result = submit_readings(
        str(batch_id), [reading.model_dump() for reading in body.readings], body.seal, current.email,
    )
    if result is None:
        raise HTTPException(404, "Weighing batch not found")
    return result
