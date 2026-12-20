def format_summary(summary):
    # Pure formatting so the page can be tested without starting a server.
    def pct(rate):
        return "no data" if rate is None else f"{rate * 100:.2f}%"

    rows = [
        {
            "payer": payer,
            "rows": stats["rows"],
            "denied": stats["denied"],
            "rate": pct(stats["rate"]),
        }
        for payer, stats in summary["by_payer"].items()
    ]
    denied = summary["denied"]
    total_rows = summary["rows"]
    amount = summary["denied_with_amount"]
    return {
        "headline": f"{denied:,} denials in {total_rows:,} rows ({pct(summary['rate'])})",
        "by_amount": (
            f"with a non-zero denial amount: {amount:,} "
            f"({pct(summary['rate_by_amount'])})"
        ),
        "payers": rows,
    }
