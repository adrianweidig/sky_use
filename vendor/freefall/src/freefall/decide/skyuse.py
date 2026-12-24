"""SkyUse addition. Load the external adapter only on explicit selection."""

from ..config import ConfigError


def create(spec_rest, config):
    if spec_rest:
        raise ConfigError("Use 'skyuse' without a model name. Select the local model in SkyUse or Eclipse.")
    try:
        from skyuse_decision_bridge import SkyUseDecider
    except ImportError:
        raise ConfigError("Install the SkyUse companion to use the SkyUse decider.") from None
    return SkyUseDecider()
