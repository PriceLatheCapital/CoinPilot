from app.strategy.sessions import session_for_hour


def test_session_boundaries():
    assert session_for_hour(0) == "Asia"
    assert session_for_hour(8) == "Asia_London"
    assert session_for_hour(9) == "London"
    assert session_for_hour(13) == "London_Newyork"
    assert session_for_hour(17) == "Newyork"
