"""State filter (state-filter slice 02): codes, bits and parsing, without a database."""
from pathlib import Path
import re
import pytest
from api.browse import parse_filters
from core import states


def test_fifty_states_and_dc_in_the_sql_bit_order():
    sql = (Path(__file__).resolve().parent/'migrations'/'013_browse_states.sql').read_text()
    array = re.search(r"array_position\(array\[(.*?)\]", sql, re.S).group(1)
    assert tuple(re.findall(r"'([A-Z]{2})'", array)) == states.CODES
    assert len(states.CODES) == 51 == len(set(states.CODES)) and 'DC' in states.CODES and 'US' not in states.CODES
    assert states.bit('AK') == 1 and states.bit('wy') == 1 << 50 < 2**63  # fits a signed bigint


@pytest.mark.parametrize('value', ['ZZ', 'US', '', 'C', 'COL', None])
def test_bit_rejects_anything_but_a_state(value):
    with pytest.raises(ValueError, match='Invalid state'):states.bit(value)


def test_parse_filters_accepts_a_state_in_any_case():
    base = {'bbox': '-106,39,-105,40'}
    assert parse_filters(base)['state'] is None
    assert parse_filters({**base, 'state': 'co'})['state'] == 'CO'
    assert parse_filters({**base, 'state': ''})['state'] is None
    with pytest.raises(ValueError, match='Invalid state'):parse_filters({**base, 'state': 'XX'})
