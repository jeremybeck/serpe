"""P3 county-section policy in physical metres; identities nest under paths."""
NO_SPLIT_UNDER_MI = 25.0
MIN_SECTION_MI = 2.0
# A county line deep in an uninterrupted twisty run remains uncut. Search at
# most two miles either way; never invent an interior cut in a bucket>=3 run.
MAX_CUT_SHIFT_MI = 2.0
TWISTY_BUCKET = 3
COVERAGE_SIMPLIFY_DEGREES = 0.001
SECTION_FIELDS = ('section_id', 'path_id', 'parent_stretch_id', 'section_index',
                  'section_count', 'prev_section_id', 'next_section_id', 'title',
                  'subtitle', 'counties', 'states')
STATE_CODES = dict(zip(
    '01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 49 50 51 53 54 55 56 60 66 69 72 78'.split(),
    'AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY AS GU MP PR VI'.split()))
