def discounted_cents(price, percent):
    """Return the price after discount, rounded down to whole cents."""
    return price * percent // 100
