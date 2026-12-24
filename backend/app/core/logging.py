import logging
import re

# A safety net, not a guarantee: the rule is still "never log a row". These patterns catch the
# shapes that leak most often — a CPT-like code, a patient identifier — and the registered
# values catch anything named at runtime.
SENSITIVE_PATTERNS = (
    re.compile(r"\b9\d{4}\b"),  # CPT-like code
    re.compile(r"\bSYN\d+\b"),  # patient identifier shape used by the sample
)
REDACTED = "[redacted]"

_registered: set[str] = set()


def register_sensitive(values):
    # Values that must never appear in a log line, e.g. payer names seen in a dataset.
    _registered.update(str(value) for value in values if value)


def redact(message):
    cleaned = str(message)
    for value in sorted(_registered, key=len, reverse=True):
        cleaned = cleaned.replace(value, REDACTED)
    for pattern in SENSITIVE_PATTERNS:
        cleaned = pattern.sub(REDACTED, cleaned)
    return cleaned


class RedactionFilter(logging.Filter):
    def filter(self, record):
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


def install(logger=None):
    # Attached to the root logger, so a logger created later is filtered too. A filter you
    # must remember to add is one you will forget.
    target = logger or logging.getLogger()
    for handler in target.handlers or [logging.StreamHandler()]:
        # Idempotent: the lifespan runs once per app start, and a reload in the same process
        # would otherwise stack a filter per start.
        if not any(isinstance(existing, RedactionFilter) for existing in handler.filters):
            handler.addFilter(RedactionFilter())
        if handler not in target.handlers:
            target.addHandler(handler)
    if not target.handlers:
        target.addHandler(logging.StreamHandler())
    return target
