from sqlalchemy import select, tuple_

from src.constants import Action
from src.database import engine
from src.domain.intake import (
    LATE, OPEN, POST, PRE, SEALED, IntakeState, Reading, missing_weighings, plan_submission,
)
from src.domain.inputs import Payload
from src.encoding import new_id, now_ms
from src.models import batch_slots, scale_tickets, weighing_batches
from src.repositories.audit import record
from src.repositories.batches import insert_batch
from src.repositories.runs import insert_run


def register_batch(code: str, trays: list, minimum: int, maximum: int, owner: str):
    row = {
        "id": new_id(), "code": code, "owner": owner,
        "minimum_loss_per_mille": minimum, "maximum_loss_per_mille": maximum,
        "trays": list(trays), "status": OPEN, "run_id": None,
        "created_at_ms": now_ms(), "sealed_at_ms": None,
    }
    with engine.begin() as connection:
        taken = connection.execute(
            select(weighing_batches.c.id).where(weighing_batches.c.code == code)
        ).first()
        if taken:
            return None
        connection.execute(weighing_batches.insert().values(**row))
        record(connection, owner, Action.REGISTER_WEIGHING, row["id"])
    return get_weighing_batch(row["id"])


def list_weighing_batches(limit: int, offset: int):
    columns = [column for column in weighing_batches.c if column.name != "trays"]
    query = select(*columns).order_by(weighing_batches.c.created_at_ms.desc(), weighing_batches.c.id.desc())
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query.limit(limit).offset(offset)).mappings()]


def get_weighing_batch(batch_id: str):
    with engine.connect() as connection:
        batch = connection.execute(
            select(weighing_batches).where(weighing_batches.c.id == batch_id)
        ).mappings().first()
        if batch is None:
            return None
        slot_rows = connection.execute(
            select(
                batch_slots.c.tray, batch_slots.c.scale,
                scale_tickets.c.ticket_no, scale_tickets.c.grams, scale_tickets.c.receipt_id,
            ).select_from(
                batch_slots.join(scale_tickets, batch_slots.c.receipt_id == scale_tickets.c.receipt_id)
            ).where(batch_slots.c.batch_id == batch_id)
        ).mappings().all()
        late_rows = connection.execute(
            select(scale_tickets).where(
                scale_tickets.c.batch_id == batch_id, scale_tickets.c.disposition == LATE,
            ).order_by(scale_tickets.c.created_at_ms, scale_tickets.c.receipt_id)
        ).mappings().all()
    return assemble(batch, slot_rows, late_rows)


def assemble(batch, slot_rows, late_rows):
    by_slot = {
        (row["tray"], row["scale"]): {
            "ticket": row["ticket_no"], "grams": row["grams"], "receipt_id": row["receipt_id"],
        }
        for row in slot_rows
    }
    return {
        "id": batch["id"], "code": batch["code"], "owner": batch["owner"],
        "status": batch["status"],
        "minimum_loss_per_mille": batch["minimum_loss_per_mille"],
        "maximum_loss_per_mille": batch["maximum_loss_per_mille"],
        "trays": [
            {"tray": tray, PRE: by_slot.get((tray, PRE)), POST: by_slot.get((tray, POST))}
            for tray in batch["trays"]
        ],
        "missing": missing_weighings(batch["trays"], set(by_slot)),
        "late_readings": [
            {
                "ticket": row["ticket_no"], "scale": row["scale"], "tray": row["tray"],
                "grams": row["grams"], "receipt_id": row["receipt_id"],
                "created_at_ms": row["created_at_ms"],
            }
            for row in late_rows
        ],
        "run_id": batch["run_id"],
        "created_at_ms": batch["created_at_ms"],
        "sealed_at_ms": batch["sealed_at_ms"],
    }


def submit_readings(batch_id: str, readings: list, seal_requested: bool, actor: str):
    with engine.begin() as connection:
        batch = connection.execute(
            select(weighing_batches).where(weighing_batches.c.id == batch_id).with_for_update()
        ).mappings().first()
        if batch is None:
            return None
        keys = {(reading["scale"], reading["ticket"]) for reading in readings}
        tickets = {}
        if keys:
            rows = connection.execute(
                select(scale_tickets).where(
                    tuple_(scale_tickets.c.scale, scale_tickets.c.ticket_no).in_(keys)
                )
            ).mappings().all()
            tickets = {(row["scale"], row["ticket_no"]): dict(row) for row in rows}
        slot_rows = connection.execute(
            select(batch_slots).where(batch_slots.c.batch_id == batch_id)
        ).mappings().all()
        slots = {(row["tray"], row["scale"]): row["receipt_id"] for row in slot_rows}
        state = IntakeState(
            sealed=batch["status"] == SEALED, trays=list(batch["trays"]),
            tickets=tickets, slots=slots,
        )
        plan = plan_submission(state, batch_id, [Reading(**reading) for reading in readings], seal_requested)
        for ticket in plan.new_tickets:
            connection.execute(scale_tickets.insert().values(created_at_ms=now_ms(), **ticket))
        for slot in plan.new_slots:
            connection.execute(batch_slots.insert().values(batch_id=batch_id, **slot))
        record(connection, actor, Action.SUBMIT_WEIGHING, batch_id)
        status = batch["status"]
        if plan.seal is not None:
            if plan.seal["already_sealed"]:
                plan.seal["run_id"] = batch["run_id"]
            elif plan.seal["sealed"]:
                final_slots = slots | {(slot["tray"], slot["scale"]): slot["receipt_id"] for slot in plan.new_slots}
                by_receipt = {ticket["receipt_id"]: ticket for ticket in _batch_tickets(connection, batch_id)}
                by_receipt.update({ticket["receipt_id"]: ticket for ticket in plan.new_tickets})
                plan.seal["run_id"] = seal_batch(connection, batch, final_slots, by_receipt, actor)
                status = SEALED
        return {
            "batch_id": batch_id, "code": batch["code"], "status": status,
            "readings": plan.results, "seal": plan.seal,
        }


def _batch_tickets(connection, batch_id: str):
    rows = connection.execute(
        select(scale_tickets).where(scale_tickets.c.batch_id == batch_id)
    ).mappings().all()
    return [dict(row) for row in rows]


def seal_batch(connection, batch, final_slots, by_receipt, actor: str) -> str:
    """称齐封批：已封称重原样生成试跑输入并排队执行。"""
    pairs = [
        {
            "code": tray,
            "in_grams": by_receipt[final_slots[(tray, PRE)]]["grams"],
            "out_grams": by_receipt[final_slots[(tray, POST)]]["grams"],
        }
        for tray in batch["trays"]
    ]
    payload = Payload.model_validate({
        "minimum_loss_per_mille": batch["minimum_loss_per_mille"],
        "maximum_loss_per_mille": batch["maximum_loss_per_mille"],
        "history": pairs, "arrivals": [], "repairs": [],
    }).model_dump(mode="json")
    input_row = insert_batch(connection, f"封批 {batch['code']}", payload, actor)
    run = insert_run(connection, input_row["id"], actor)
    connection.execute(
        weighing_batches.update().where(weighing_batches.c.id == batch["id"]).values(
            status=SEALED, sealed_at_ms=now_ms(), run_id=run["id"],
        )
    )
    record(connection, actor, Action.SEAL_WEIGHING, batch["id"])
    return run["id"]
