from __future__ import annotations

import pytest

from poker_core.config import GameConfig


@pytest.mark.parametrize(
    "config",
    [
        GameConfig(ante=0),
        GameConfig(starting_stack=19),
        GameConfig(player_count=4),
        GameConfig(starting_stack=2000, ante=-1),
    ],
)
def test_invalid_configuration_fails_at_startup(config: GameConfig) -> None:
    with pytest.raises(ValueError):
        config.validate()


def test_default_configuration_matches_frozen_rules() -> None:
    config = GameConfig()
    config.validate()
    assert config.ante == 10
    assert config.button_blind == 10
    assert config.starting_stack == 2000
    assert config.player_count == 3
