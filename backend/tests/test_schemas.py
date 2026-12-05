import pytest
from pydantic import ValidationError

from app.modules.players.schemas import PlayerCreate


def test_valid_username():
    assert PlayerCreate(username="artemiy_01").username == "artemiy_01"


@pytest.mark.parametrize("username", ["ab", "MixedCase", "space name", "bad!", "a" * 33])
def test_invalid_username(username):
    with pytest.raises(ValidationError):
        PlayerCreate(username=username)


def test_reject_unknown_field():
    with pytest.raises(ValidationError):
        PlayerCreate(username="player_one", admin=True)
