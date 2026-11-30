"""烘前/烘后分秤报收、同批托盘配对与封批判定的纯规则。"""

from dataclasses import dataclass, field

from src.encoding import new_id

PRE = "pre"
POST = "post"
SIDES = (PRE, POST)

OPEN = "open"
SEALED = "sealed"

ACCEPTED = "accepted"    # 收下，占用同批同托盘该秤的唯一槽位
DUPLICATE = "duplicate"  # 原单重试：不新增读数，仍拿原回执
REJECTED = "rejected"    # 退回：同秤同号内容被改、槽位已占或托盘未登记
LATE = "late"            # 封批后到达：另存，不并入已封称重

TICKET_CONFLICT = "ticket_conflict"
SLOT_FILLED = "slot_filled"
TRAY_NOT_REGISTERED = "tray_not_registered"


@dataclass(frozen=True)
class Reading:
    scale: str
    ticket: str
    tray: str
    grams: int


@dataclass
class IntakeState:
    sealed: bool
    trays: list
    tickets: dict  # (scale, ticket_no) -> 已登记票单，秤号全局唯一
    slots: dict    # (tray, scale) -> receipt_id，仅同批内配对


@dataclass
class Plan:
    results: list = field(default_factory=list)
    new_tickets: list = field(default_factory=list)
    new_slots: list = field(default_factory=list)
    seal: dict | None = None


def missing_weighings(trays, slots):
    """指出哪些托盘还缺哪一称。"""
    return [
        {"tray": tray, "side": side}
        for tray in trays
        for side in SIDES
        if (tray, side) not in slots
    ]


def plan_submission(state: IntakeState, batch_id: str, readings, seal_requested: bool) -> Plan:
    """按提交顺序规划一组读数和可选的封批；封批前收下的都算进去。"""
    tickets = dict(state.tickets)
    slots = dict(state.slots)
    plan = Plan()
    for reading in readings:
        key = (reading.scale, reading.ticket)
        seen = tickets.get(key)
        if seen is not None:
            same = (
                seen["batch_id"] == batch_id
                and seen["tray"] == reading.tray
                and seen["grams"] == reading.grams
            )
            plan.results.append({
                "scale": reading.scale, "ticket": reading.ticket, "tray": reading.tray,
                "grams": reading.grams, "outcome": DUPLICATE if same else REJECTED,
                "receipt_id": seen["receipt_id"] if same else None,
                "reason": None if same else TICKET_CONFLICT,
            })
            continue
        if reading.tray not in state.trays:
            plan.results.append({
                "scale": reading.scale, "ticket": reading.ticket, "tray": reading.tray,
                "grams": reading.grams, "outcome": REJECTED,
                "receipt_id": None, "reason": TRAY_NOT_REGISTERED,
            })
            continue
        if not state.sealed and (reading.tray, reading.scale) in slots:
            plan.results.append({
                "scale": reading.scale, "ticket": reading.ticket, "tray": reading.tray,
                "grams": reading.grams, "outcome": REJECTED,
                "receipt_id": None, "reason": SLOT_FILLED,
            })
            continue
        ticket = {
            "receipt_id": new_id(), "scale": reading.scale, "ticket_no": reading.ticket,
            "batch_id": batch_id, "tray": reading.tray, "grams": reading.grams,
            "disposition": LATE if state.sealed else ACCEPTED,
        }
        tickets[key] = ticket
        plan.new_tickets.append(ticket)
        outcome = LATE if state.sealed else ACCEPTED
        if not state.sealed:
            slots[(reading.tray, reading.scale)] = ticket["receipt_id"]
            plan.new_slots.append({
                "tray": reading.tray, "scale": reading.scale, "receipt_id": ticket["receipt_id"],
            })
        plan.results.append({
            "scale": reading.scale, "ticket": reading.ticket, "tray": reading.tray,
            "grams": reading.grams, "outcome": outcome,
            "receipt_id": ticket["receipt_id"], "reason": None,
        })
    if seal_requested:
        if state.sealed:
            plan.seal = {"attempted": True, "sealed": True, "already_sealed": True, "missing": [], "run_id": None}
        else:
            missing = missing_weighings(state.trays, slots)
            plan.seal = {
                "attempted": True, "sealed": not missing, "already_sealed": False,
                "missing": missing, "run_id": None,
            }
    return plan
