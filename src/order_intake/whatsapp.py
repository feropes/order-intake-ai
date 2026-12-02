"""Twilio WhatsApp helpers: signature check and reply formatting."""

import base64
import hashlib
import hmac
from xml.sax.saxutils import escape

from order_intake.schemas import ParsedOrder


def valid_signature(auth_token: str, url: str, params: dict[str, str], signature: str) -> bool:
    # https://www.twilio.com/docs/usage/security#validating-requests
    payload = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature)


def euros(cents: int) -> str:
    return f"{cents / 100:.2f} €".replace(".", ",")


def format_reply(order: ParsedOrder) -> str:
    if order.needs_clarification:
        return order.needs_clarification
    if not order.lines:
        return "Olá! Não encontrámos produtos do menu na sua mensagem. Pode indicar o que deseja?"
    lines = [
        f"• {line.quantity}x {line.name} — {euros(line.line_total_cents)}" for line in order.lines
    ]
    parts = ["Recebemos o seu pedido:", *lines, f"Total: {euros(order.total_cents)}"]
    if order.delivery_date:
        parts.append(f"Entrega: {order.delivery_date:%d/%m/%Y}")
    if order.unmatched:
        parts.append(f"Não temos: {', '.join(order.unmatched)}")
    parts.append("Vamos confirmar a disponibilidade e respondemos em breve.")
    return "\n".join(parts)


def twiml(text: str) -> str:
    body = f"<Response><Message>{escape(text)}</Message></Response>"
    return '<?xml version="1.0" encoding="UTF-8"?>' + body
