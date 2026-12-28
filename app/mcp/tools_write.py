"""Ändernde Werkzeuge des MCP-Endpunkts (Change agenten-mcp-zugang, Aufgaben 3.3 und 3.4).

Stufe 1 (ändernd): als überwiesen markieren, Zahlart/Fälligkeit korrigieren, Empfänger setzen,
für den SevDesk-Export vormerken. Stufe 2 (einschneidend): einzelne Rechnung nach SevDesk
exportieren. Alle Werkzeuge rufen die vorhandene Logik in `PaperlessSync` auf (dieselben Regeln
wie die Oberfläche) und reichen den Auslöser (`ctx.actor`) weiter. Antworten sind kurze deutsche
Texte mit Link, nie Rohantworten von Paperless oder SevDesk. Das Aufrufprotokoll schreibt die
Registry, nicht die Handler.
"""

from __future__ import annotations

import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.mcp.registry import ToolContext, ToolDef, ToolError, ToolOutput, register
from app.sevdesk_export_checks import ExportStatus
from app.zahlart import PAYMENT_LABELS

_HUMAN = "Ein Mensch muss das in Lector entscheiden."


PaymentMethod = Literal["ueberweisung", "lastschrift", "karte_paypal", "bezahlt", "unbekannt"]


class _InvoiceId(BaseModel):
    invoice_id: int = Field(ge=1, description="Lector-ID der Rechnung")


class SetPaidIn(_InvoiceId):
    paid: bool = Field(default=True, description="true = überwiesen, false = Markierung aufheben")


class SetPaymentMethodIn(_InvoiceId):
    payment_method: PaymentMethod | None = Field(
        default=None, description="Zahlart; ohne Angabe bleibt die bisherige"
    )
    due_date: datetime.date | None = Field(
        default=None, description="Fälligkeit (JJJJ-MM-TT); ohne Angabe bleibt die bisherige"
    )


class SetRecipientIn(_InvoiceId):
    recipient: str | None = Field(
        default=None, description="Empfänger wie in der Auswahl in Paperless; leer entfernt ihn"
    )


def _link(ctx: ToolContext, invoice_id: int) -> str:
    base = (getattr(ctx.settings, "lector_public_url", "") or "").strip().rstrip("/")
    return f"{base}/invoices/{invoice_id}"


def _invoice_or_error(ctx: ToolContext, invoice_id: int):
    inv = ctx.repo.get_invoice(invoice_id)
    if inv is None:
        raise ToolError(f"Rechnung {invoice_id} nicht gefunden.", target=str(invoice_id))
    return inv


async def _set_paid(ctx: ToolContext, args: SetPaidIn) -> ToolOutput:
    _invoice_or_error(ctx, args.invoice_id)
    await ctx.sync.set_paid(args.invoice_id, args.paid, actor=ctx.actor)
    state = "als überwiesen markiert" if args.paid else "Markierung ‚überwiesen‘ aufgehoben"
    return ToolOutput(
        text=f"Rechnung {args.invoice_id}: {state}. {_link(ctx, args.invoice_id)}",
        structured={"invoice_id": args.invoice_id, "paid": args.paid},
        target=str(args.invoice_id),
    )


async def _set_payment_method(ctx: ToolContext, args: SetPaymentMethodIn) -> ToolOutput:
    inv = _invoice_or_error(ctx, args.invoice_id)
    if args.payment_method is None and args.due_date is None:
        raise ToolError("Bitte Zahlart oder Fälligkeit angeben.", target=str(args.invoice_id))
    method = args.payment_method or inv.payment_method
    if method is None:
        raise ToolError(
            "Bitte eine Zahlart angeben, die Rechnung hat noch keine.", target=str(args.invoice_id)
        )
    due = args.due_date if args.due_date is not None else inv.due_date
    try:
        found = await ctx.sync.set_payment_method(args.invoice_id, method, due)
    except ValueError as exc:
        raise ToolError(str(exc), target=str(args.invoice_id)) from exc
    if not found:
        raise ToolError(f"Rechnung {args.invoice_id} nicht gefunden.", target=str(args.invoice_id))
    due_text = f", fällig am {due.strftime('%d.%m.%Y')}" if due else ""
    return ToolOutput(
        text=(
            f"Rechnung {args.invoice_id}: Zahlart {PAYMENT_LABELS[method]}{due_text} gesetzt. "
            f"{_link(ctx, args.invoice_id)}"
        ),
        structured={
            "invoice_id": args.invoice_id,
            "payment_method": method,
            "due_date": due.isoformat() if due else None,
        },
        target=str(args.invoice_id),
    )


async def _set_recipient(ctx: ToolContext, args: SetRecipientIn) -> ToolOutput:
    inv = _invoice_or_error(ctx, args.invoice_id)
    label = (args.recipient or "").strip() or None
    if not await ctx.sync.set_recipient(inv.paperless_id, label):
        raise ToolError(
            "Dieser Empfänger ist in Paperless nicht als Auswahl vorhanden "
            "oder die Empfängerfunktion ist aus.",
            target=str(args.invoice_id),
        )
    state = f"Empfänger {label} gesetzt" if label else "Empfänger entfernt"
    return ToolOutput(
        text=f"Rechnung {args.invoice_id}: {state}. {_link(ctx, args.invoice_id)}",
        structured={"invoice_id": args.invoice_id, "recipient": label},
        target=str(args.invoice_id),
    )


async def _queue_sevdesk_export(ctx: ToolContext, args: _InvoiceId) -> ToolOutput:
    _invoice_or_error(ctx, args.invoice_id)
    state, text = ctx.sync.queue_for_export(args.invoice_id, actor=ctx.actor)
    link = _link(ctx, args.invoice_id)
    target = str(args.invoice_id)
    structured = {"invoice_id": args.invoice_id, "result": state, "reason": None}
    if state == "queued":
        message = f"Rechnung {args.invoice_id} für den SevDesk-Export vorgemerkt, nicht exportiert."
    elif state == "review":
        structured["reason"] = text
        message = (
            f"Rechnung {args.invoice_id} nicht vorgemerkt, sie steht zur Prüfung: {text}. "
            f"{_HUMAN}"
        )
    elif state == "blocked":
        raise ToolError(
            f"Rechnung {args.invoice_id} nicht vorgemerkt: {text}. {_HUMAN}", target=target
        )
    else:
        message = f"Rechnung {args.invoice_id} unverändert: {text}."
    return ToolOutput(text=f"{message} {link}", structured=structured, target=target)


async def _export_to_sevdesk(ctx: ToolContext, args: _InvoiceId) -> ToolOutput:
    _invoice_or_error(ctx, args.invoice_id)
    target = str(args.invoice_id)
    outcome = await ctx.sync.export_invoice(args.invoice_id, confirmed=False, actor=ctx.actor)
    status = outcome.status
    if status == ExportStatus.EXPORTED:
        return ToolOutput(
            text=(
                f"Rechnung {args.invoice_id} nach SevDesk exportiert, Beleg {outcome.voucher_id}. "
                f"{_link(ctx, args.invoice_id)}"
            ),
            structured={"invoice_id": args.invoice_id, "voucher_id": outcome.voucher_id},
            target=target,
        )
    if status == ExportStatus.BLOCKED:
        raise ToolError(f"Export gesperrt: {outcome.message}. {_HUMAN}", target=target)
    if status == ExportStatus.NEEDS_CONFIRMATION:
        reasons = "; ".join(outcome.reasons) or outcome.message
        raise ToolError(
            f"Export nicht ausgeführt, Rückfrage nötig: {reasons}. {_HUMAN}", target=target
        )
    if status == ExportStatus.SKIPPED:
        raise ToolError(f"Export nicht ausgeführt: {outcome.message}.", target=target)
    if status == ExportStatus.UNCERTAIN:
        raise ToolError(
            "Der Ausgang des Exports ist unklar, der Beleg könnte angelegt sein. "
            f"Nicht erneut versuchen. {_HUMAN}",
            target=target,
        )
    raise ToolError(
        f"Der Export ist fehlgeschlagen (kein Beleg angelegt). Details stehen in Lector. {_HUMAN}",
        target=target,
    )


register(
    ToolDef(
        name="set_paid",
        tier=1,
        description="Markiert eine Rechnung als überwiesen oder hebt die Markierung auf.",
        input_model=SetPaidIn,
        kind="write",
        handler=_set_paid,
        feature="paperless_sync",
        title="Als überwiesen markieren",
    )
)
register(
    ToolDef(
        name="set_payment_method",
        tier=1,
        description="Korrigiert Zahlart und/oder Fälligkeit einer Rechnung (Herkunft: manuell).",
        input_model=SetPaymentMethodIn,
        kind="write",
        handler=_set_payment_method,
        feature="paperless_sync",
        title="Zahlart korrigieren",
    )
)
register(
    ToolDef(
        name="set_recipient",
        tier=1,
        description="Setzt oder entfernt den Empfänger einer Rechnung (Auswahl aus Paperless).",
        input_model=SetRecipientIn,
        kind="write",
        handler=_set_recipient,
        feature="paperless_sync",
        title="Empfänger setzen",
    )
)
register(
    ToolDef(
        name="queue_sevdesk_export",
        tier=1,
        description=(
            "Merkt eine Rechnung für den SevDesk-Export vor. Exportiert nicht; bei Sperre oder "
            "Rückfragegrund (z. B. mögliche Dublette) wird nicht vorgemerkt und der Grund genannt."
        ),
        input_model=_InvoiceId,
        kind="write",
        handler=_queue_sevdesk_export,
        feature="sevdesk_export",
        title="Für SevDesk vormerken",
    )
)
register(
    ToolDef(
        name="export_to_sevdesk",
        tier=2,
        description=(
            "Exportiert eine einzelne Rechnung nach SevDesk. Bricht bei Sperre oder "
            "Rückfragegrund ab; Bestätigen kann nur ein Mensch in Lector."
        ),
        input_model=_InvoiceId,
        kind="destructive",
        handler=_export_to_sevdesk,
        feature="sevdesk_export",
        title="Nach SevDesk exportieren",
    )
)
