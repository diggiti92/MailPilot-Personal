"""Recognize fresh incoming mail for local Windows notifications."""

from datetime import datetime

def new_incoming_since(record, received, baseline):
    """Check the trusted server receipt against the previous inbox sync boundary."""
    if record.get('direction') != 'Входящее':
        return False
    return received_since(received, baseline)


def received_since(received, baseline):
    try:
        received_at = datetime.fromisoformat(received)
        baseline_at = datetime.fromisoformat(baseline)
    except (TypeError, ValueError):
        return False
    # IMAP's INTERNALDATE has second precision. An equal boundary can be newer
    # than the previous inbox listing; already indexed identities are excluded by the caller.
    return (received_at.utcoffset() is not None and baseline_at.utcoffset() is not None
            and received_at >= baseline_at)
