from app.signal_state import initialize_or_get_new_signal_ids


def test_first_run_suppresses_historical_signals():
    new_ids, state = initialize_or_get_new_signal_ids(
        ["old-1", "old-2"],
        {},
    )
    assert new_ids == []
    assert state["signal_history_initialized"] is True
    assert set(state["sent_signal_ids"]) == {"old-1", "old-2"}


def test_later_run_returns_only_new_signals():
    state = {
        "signal_history_initialized": True,
        "sent_signal_ids": ["old-1"],
    }
    new_ids, state = initialize_or_get_new_signal_ids(
        ["old-1", "new-1"],
        state,
    )
    assert new_ids == ["new-1"]
    assert set(state["sent_signal_ids"]) == {"old-1", "new-1"}
