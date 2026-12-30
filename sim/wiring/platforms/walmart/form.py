"""登记一家沃尔玛的店要填哪几格。"""

from sim.wiring.platforms import Cell

FORM = (Cell("client_id", "Client ID"), Cell("client_secret", "Client Secret", secret=True))
