"""Deterministic submission oracles. Observed interface signals only, never model judgment."""
import re

NEGATIVE_STATUS = r"\b(no|not|never|unsuccessful|failed|failure|error|unable|cannot|already|duplicate|exists)\b"
POSITIVE_STATUS = (r"\b(success|successfully|created|registered|accepted|saved|added|recorded|"
                   r"updated|thank you)\b")
# Only says that something was sent. It needs an answer of the server that agrees.
SENT = r"\b(submitted|sent)\b"
REJECTION_SIGNAL = (
    r"\b(invalid|required|error|failed|failure|rejected|must|unable|cannot|too short|too long|"
    r"not valid|(?:does|do) not match|(?:doesn|don)['’]t match|mismatch|already exists|"
    r"please (?:enter|correct|check|provide|select|choose|fix)|enter a valid)\b"
)


def explicit_acceptance(status: str) -> bool:
    """Conservative UI signal, never a model judgment or proof of a backend write."""
    return not re.search(NEGATIVE_STATUS, status, re.I) and bool(
        re.search(POSITIVE_STATUS, status, re.I)
    )


def explicit_rejection(messages: list[str]) -> bool:
    return any(re.search(REJECTION_SIGNAL, text, re.I) for text in messages)


def natively_blocked(snapshot: dict) -> bool:
    """The browser refused to submit: invalid events fired and no submit event followed."""
    probe = snapshot.get("probe")
    return bool(probe and probe["invalid"] and not probe["submitted"])


def saved(writes: list[dict]) -> bool:
    return any(item["status"] < 400 for item in writes) and not any(
        item["status"] >= 400 for item in writes)


def judge_submission(snapshot: dict, baseline: dict) -> tuple[bool, bool]:
    """Return (accepted, rejected). Both false means inconclusive.

    The strongest sign first: what the form says about a field, then messages, then the answer of
    the server to the saving request. A successful answer counts only when the form is gone, because
    some servers answer 200 and put the error into the text.

    Messages already visible before submission are ignored. Native validity counts only when it
    actually blocked submission; otherwise an application that ignores its own declared
    constraints would look like it rejected the input, hiding the defect.
    """
    statuses = [text for text in snapshot["statuses"] if text not in baseline["statuses"]]
    alerts = [text for text in snapshot["alerts"] if text not in baseline["alerts"]]
    probe = snapshot.get("probe") or {"invalid": []}
    flagged = any(item["flagged"] for item in snapshot["validity"])
    if snapshot.get("problems"):
        return False, True
    toasts = snapshot.get("toasts", [])
    if any(item["kind"] == "error" or (item["kind"] != "success" and explicit_rejection([item["text"]])
                                       and not explicit_acceptance(item["text"])) for item in toasts):
        return False, True
    if any(item["kind"] == "success" or explicit_acceptance(item["text"]) for item in toasts):
        return True, False
    if explicit_rejection(alerts) or (alerts and (probe["invalid"] or flagged)):
        return False, True
    if any(explicit_acceptance(text) for text in [*statuses, *alerts]):
        return True, False
    if natively_blocked(snapshot) or flagged or explicit_rejection(statuses):
        return False, True
    if snapshot.get("general"):
        return False, True
    writes = snapshot.get("writes", [])
    if any(item["status"] in {400, 409, 413, 415, 422} for item in writes):
        return False, True
    texts = [*statuses, *alerts, *(item["text"] for item in toasts)]
    sent = any(re.search(SENT, text, re.I) and not re.search(NEGATIVE_STATUS, text, re.I)
               for text in texts)
    return saved(writes) and (sent or not snapshot.get("form_open", True)), False
