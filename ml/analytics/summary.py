from ml.data.dictionary import target_column


def _rate(numerator, denominator):
    # A rate without its denominator is not a fact, so callers always get both.
    return round(numerator / denominator, 4) if denominator else None


def build_summary(frame):
    total = len(frame)
    if total == 0:
        return {
            "rows": 0,
            "denied": 0,
            "denied_with_amount": 0,
            "rate": None,
            "rate_by_amount": None,
            "by_payer": {},
        }

    # Two definitions, both reported: a denial is recorded when the count is positive, but
    # 74 of those rows carry a zero denial amount. Publishing one number without the other
    # would hide a discrepancy someone will eventually find.
    denied = int((frame["Denial Count"] > 0).sum())
    with_amount = int((frame["Denial Amount"] > 0).sum())

    by_payer = {}
    # sort=True is the guarantee that two runs print payers in the same order.
    for payer, group in frame.groupby("Payer Name", dropna=False, sort=True):
        rows = int(len(group))
        payer_denied = int((group["Denial Count"] > 0).sum())
        by_payer[str(payer)] = {
            "rows": rows,
            "denied": payer_denied,
            "rate": _rate(payer_denied, rows),
        }

    return {
        "rows": total,
        "denied": denied,
        "denied_with_amount": with_amount,
        "rate": _rate(denied, total),
        "rate_by_amount": _rate(with_amount, total),
        "by_payer": by_payer,
        "labelled": int(frame[target_column()].notna().sum()),
    }
