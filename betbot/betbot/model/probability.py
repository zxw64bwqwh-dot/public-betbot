import math


def normal_cdf(x: float, mu: float, sigma: float) -> float:
    if sigma <= 0:
        raise ValueError("sigma must be > 0")
    z = (x - mu) / (sigma * math.sqrt(2.0))
    return 0.5 * (1.0 + math.erf(z))


def prob_over(total_line: float, mu: float, sigma: float) -> float:
    return 1.0 - normal_cdf(total_line, mu, sigma)


def prob_under(total_line: float, mu: float, sigma: float) -> float:
    return normal_cdf(total_line, mu, sigma)


def american_to_decimal(american: int) -> float:
    if american == 0:
        raise ValueError("american odds cannot be 0")
    if american > 0:
        return 1.0 + (american / 100.0)
    return 1.0 + (100.0 / abs(american))


def implied_prob_from_american(american: int) -> float:
    # Implied probability INCLUDING vig
    if american > 0:
        return 100.0 / (american + 100.0)
    return abs(american) / (abs(american) + 100.0)


def devig_two_way(p_a: float, p_b: float) -> tuple[float, float]:
    """
    Remove vig by normalizing two implied probabilities.
    Returns (p_a_fair, p_b_fair).
    """
    s = p_a + p_b
    if s <= 0:
        return 0.5, 0.5
    return p_a / s, p_b / s


def expected_value(p_win: float, american: int) -> float:
    """
    EV in units risked=1.
      win profit = dec-1
      lose = -1
    """
    dec = american_to_decimal(american)
    win_profit = dec - 1.0
    return p_win * win_profit - (1.0 - p_win)
