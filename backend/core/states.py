"""The 50 states plus DC, as the road pipeline codes them (roads.states).

The bit order is serpe_state_bit() in migration 013: road_browse.state_mask has bit
i set when the road crosses CODES[i]. The pipeline's unassigned code 'US' has no bit.
test_states checks this list against the SQL function.
"""
CODES = ('AK','AL','AR','AZ','CA','CO','CT','DC','DE','FL','GA','HI','IA','ID','IL','IN',
         'KS','KY','LA','MA','MD','ME','MI','MN','MO','MS','MT','NC','ND','NE','NH','NJ','NM','NV','NY','OH','OK','OR',
         'PA','RI','SC','SD','TN','TX','UT','VA','VT','WA','WI','WV','WY')
# road_browse holds trustworthy states from this serving version on (migration 013).
SERVING_VERSION = 13


def bit(code):
    """The state's bit in road_browse.state_mask; ValueError for anything but a known code."""
    try:return 1 << CODES.index(code.upper())
    except (AttributeError,ValueError):raise ValueError('Invalid state') from None
