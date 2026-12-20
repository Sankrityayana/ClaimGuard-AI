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


def format_eda(eda):
    # Same rule as the summary: a count without its denominator is not a fact.
    def pct(share):
        return "no data" if share is None else f"{share * 100:.1f}%"

    return {
        "categories": [
            {"category": r["category"], "denials": r["denials"], "share": pct(r["share"])}
            for r in eda["categories"]
        ],
        "payers": [
            {
                "payer": r["value"],
                "rows": r["rows"],
                "denied": r["denied"],
                "rate": pct(r["rate"]),
            }
            for r in eda["payers"]
        ],
        "locations": [
            {
                "location": r["value"],
                "rows": r["rows"],
                "denied": r["denied"],
                "rate": pct(r["rate"]),
            }
            for r in eda["locations"]
        ],
        "bands": [
            {"band": r["band"], "denials": r["denials"], "share": pct(r["share"])}
            for r in eda["bands"]
        ],
        "associations": [
            {"column": r["column"], "cramers_v": f"{r['cramers_v']:.3f}"}
            for r in eda["associations"]
        ],
    }
