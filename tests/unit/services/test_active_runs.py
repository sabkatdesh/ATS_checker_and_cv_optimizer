from app.services.active_runs import ActiveRuns


def test_a_session_is_busy_until_its_last_run_leaves():
    runs = ActiveRuns()
    with runs.track("a"):
        with runs.track("a"):
            assert runs.if_idle("a", lambda: True) is None
        assert runs.if_idle("a", lambda: True) is None
        assert runs.if_idle("b", lambda: False) is False
    assert runs.if_idle("a", lambda: True) is True
