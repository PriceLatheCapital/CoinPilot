def initialize_or_get_new_signal_ids(
    signal_ids: list[str],
    state: dict,
) -> tuple[list[str], dict]:
    sent = set(state.get("sent_signal_ids", []))

    if not state.get("signal_history_initialized", False):
        sent.update(signal_ids)
        state["signal_history_initialized"] = True
        state["sent_signal_ids"] = list(sent)[-1000:]
        return [], state

    new_ids = [signal_id for signal_id in signal_ids if signal_id not in sent]
    sent.update(new_ids)
    state["sent_signal_ids"] = list(sent)[-1000:]
    return new_ids, state
