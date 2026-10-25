"""Country-name scale policy, deliberately independent of boundary LOD."""
class CountryLabelPolicy:
    # Logical viewport pixels per geographic scene degree (not relative zoom).
    close_enter = 64.0
    close_leave = 52.0
    strategy_enter = 6.5
    strategy_leave = 5.5

    def __init__(self):
        self.band = 'world'

    def update(self, scale):
        if self.band == 'close':
            if scale > self.close_leave: return self.band
            self.band = 'strategy'
        elif scale >= self.close_enter:
            self.band = 'close'
            return self.band
        if self.band == 'world' and scale >= self.strategy_enter:
            self.band = 'strategy'
        elif self.band == 'strategy' and scale < self.strategy_leave:
            self.band = 'world'
        return self.band
