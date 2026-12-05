"""D5.2: custom session rules for C01 gates."""

GAP_MS = 2 * 60 * 1000


def add_event(state, event_ms):
    """Return (new_state, completed_session).

    State contains (first_event_ms, last_event_ms, count).
    Events are processed in event-time order per gate.
    """
    if state is None:
        return (event_ms, event_ms, 1), None

    first, last, count = state

    if event_ms < last:
        raise ValueError("Events must be ordered by event_time")

    if event_ms - last > GAP_MS:
        completed = finish_session(state)
        return (event_ms, event_ms, 1), completed

    return (first, event_ms, count + 1), None


def finish_session(state):
    """Session ends two minutes after its last event."""
    first, last, count = state
    return first, last + GAP_MS, count