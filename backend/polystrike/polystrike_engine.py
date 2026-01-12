import math
from typing import Optional

from scipy.stats import norm


def calculate_probability(
    spot: float,
    strike: float,
    time_left_seconds: float,
    sigma_15s: float,
    ema_slope: Optional[float],
) -> float:
    if time_left_seconds <= 0:
        return 0.0 if spot < strike else 1.0
    if sigma_15s <= 0:
        return 0.0 if spot < strike else 1.0

    sigma_adj = sigma_15s
    if time_left_seconds < 300:
        sigma_adj *= 1.5

    std_dev_move = spot * (sigma_adj / math.sqrt(15)) * math.sqrt(time_left_seconds)
    if std_dev_move <= 0:
        return 0.0 if spot < strike else 1.0

    z_score = (spot - strike) / std_dev_move
    prob_yes = norm.cdf(z_score)

    if ema_slope is not None:
        if ema_slope > 0.0001:
            prob_yes += 0.05
        elif ema_slope < -0.0001:
            prob_yes -= 0.05

    if prob_yes < 0.0:
        return 0.0
    if prob_yes > 1.0:
        return 1.0
    return prob_yes
