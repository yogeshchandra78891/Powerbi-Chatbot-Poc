from __future__ import annotations

from app.schemas import ChatRequest


class MockService:
    def respond(self, request: ChatRequest, filters: dict[str, list[str]]) -> tuple[str, list[dict]]:
        question = request.question.lower()
        payment_methods = {value.lower() for value in filters.get("payment_method", [])}
        if "upi" in question or "upi" in payment_methods:
            return "There are 24 sales records with UPI as the payment method. This is mock data.", [{"UPI Orders": 24}]
        if "total" in question and any(word in question for word in ("record", "sale", "order")):
            return "There are 100 sales records. This is mock data.", [{"Total Records": 100}]
        return "Mock mode supports only total sales records and UPI order-count scenarios.", []
