from __future__ import annotations

from dataclasses import dataclass
from .models import ParsedDocument

# Transparent keyword rules are intentionally used instead of an opaque model.
# The score is a heuristic ranking signal, not a calibrated probability.
DOCUMENT_TYPES: dict[str, tuple[str, ...]] = {
    "hotel_invoice": ("酒店发票", "住宿发票", "住宿费发票", "hotel invoice"),
    "travel_ticket": ("航空运输电子客票行程单", "电子客票行程单", "火车票", "高铁票", "铁路电子客票", "机票", "行程单", "itinerary"),
    "conference_notice": ("会议通知", "会议邀请函", "参会通知", "邀请函", "conference notice", "conference invitation"),
    "payment_proof": ("付款凭证", "付款记录", "支付凭证", "支付记录", "银行回单", "交易记录", "微信支付", "支付宝", "payment receipt", "payment proof"),
    "reimbursement_form": ("差旅费报销单", "费用报销单", "报销单", "reimbursement form"),
    "transcript": ("成绩单", "成绩证明", "transcript"),
    "application_form": ("申请表", "申请书", "application form"),
    "award_certificate": ("获奖证明", "获奖证书", "荣誉证书", "award certificate"),
    "identity_document": ("身份证", "身份证明", "学生证", "identity document", "student id"),
    "invoice": ("增值税电子普通发票", "电子发票", "发票", "invoice", "电子票据"),
}

@dataclass(slots=True)
class Classification:
    file_name: str
    document_type: str
    confidence: float
    matched_terms: list[str]
    needs_review: bool

def classify_document(document: ParsedDocument) -> Classification:
    name = document.file_name.lower()
    text = document.text.lower()
    ranked: list[tuple[int, int, str, list[str]]] = []
    for priority, (category, terms) in enumerate(DOCUMENT_TYPES.items()):
        matched: list[str] = []
        score = 0
        for term in terms:
            needle = term.lower()
            if needle in name:
                score += 3
                matched.append(term)
            elif needle in text:
                score += 1
                matched.append(term)
        if score:
            ranked.append((score, -priority, category, matched))
    if not ranked:
        return Classification(document.file_name, "unknown", 0.0, [], True)
    ranked.sort(reverse=True)
    best_score, _, category, terms = ranked[0]
    second_category = ranked[1][2] if len(ranked) > 1 else None
    second_score = ranked[1][0] if len(ranked) > 1 else 0
    # A specific subtype (hotel invoice) naturally also matches its parent (invoice).
    subtype_parent = {"hotel_invoice": "invoice"}
    parent_overlap = subtype_parent.get(category) == second_category
    tied = second_score == best_score and not parent_overlap
    # Confidence is deliberately conservative and must not be read as a probability.
    confidence = 0.45 if tied else 0.65 if best_score == 1 else 0.82 if best_score < 4 else 0.93
    return Classification(document.file_name, category, confidence, terms, tied or confidence < 0.7)

def classify_documents(documents: list[ParsedDocument]) -> list[Classification]:
    return [classify_document(document) for document in documents]
