"""Length-weighted surface classification, reusable for paths and future sections.

Policy: P1b DECISION-holdout.md, including the tertiary tripwire ruling.
Optional upgrades ship off unless their independent leave-one-out gates pass.
"""
from dataclasses import dataclass
import re

TERTIARY_PRIOR_PAVED = False
RULE5_ENABLED = False
RULE5_LANES_SPEED_ENABLED = False
INHERITANCE_ENABLED = False
INHERIT_PAVED_SHARE = 0.80
PAVED_ONLY_UNPAVED_LIMIT = 0.10
PAVED_ONLY_UNKNOWN_LIMIT = 0.20
DIRT_LEAKAGE_LIMIT = 0.05
MIN_PAVED_LANES = 2
MIN_PAVED_SPEED_MPH = 35.0
PAVED_PRIOR_HIGHWAYS = frozenset({
    'motorway', 'trunk', 'primary', 'secondary',
    'motorway_link', 'trunk_link', 'primary_link', 'secondary_link',
})
PAVED_SURFACES = frozenset({
    'asphalt', 'paved', 'concrete', 'chipseal', 'paving_stones', 'sett', 'metal', 'wood',
})
ROUGH_SMOOTHNESS = frozenset({'bad', 'very_bad', 'horrible', 'very_horrible', 'impassable'})
UNPAVED_TRACKTYPES = frozenset({'grade2', 'grade3', 'grade4', 'grade5'})
SURFACE_COLUMNS = ('surface_class', 'paved_share', 'unpaved_share', 'unknown_share', 'surface_assumed')


@dataclass(frozen=True)
class WaySurface:
    surface: str
    assumed: bool = False
    reason: str = 'no_evidence'


def tag(value):
    return str(value or '').strip().lower()


def is_paved_surface(value):
    value = tag(value)
    return value in PAVED_SURFACES or value.startswith('concrete:')


def speed_mph(value):
    match = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*(mph|km/h|kph)?\s*', str(value or ''), re.I)
    if not match:
        return None
    return float(match[1]) / (1 if (match[2] or '').lower() == 'mph' else 1.609344)


def classify_way(tags, *, rule5=RULE5_ENABLED, lanes_speed=RULE5_LANES_SPEED_ENABLED,
                 tertiary_prior=TERTIARY_PRIOR_PAVED):
    if tag(tags.get('surface')):
        return WaySurface('paved' if is_paved_surface(tags['surface']) else 'unpaved', reason='surface')
    # grade1 includes compacted dirt; it is not positive paved evidence.
    if tag(tags.get('tracktype')) in UNPAVED_TRACKTYPES:
        return WaySurface('unpaved', reason='tracktype')
    if tag(tags.get('smoothness')) in ROUGH_SMOOTHNESS:
        return WaySurface('unpaved', reason='smoothness')
    highway = tag(tags.get('highway'))
    if highway in PAVED_PRIOR_HIGHWAYS or (tertiary_prior and highway == 'tertiary'):
        return WaySurface('paved', True, 'class_prior')
    if rule5 and highway in {'tertiary', 'unclassified'}:
        if tag(tags.get('lit')) == 'yes' or tag(tags.get('smoothness')) in {'excellent', 'good'}:
            return WaySurface('paved', True, 'rule5')
        lanes = [int(v.strip()) for v in re.split('[;|]', str(tags.get('lanes') or '')) if v.strip().isdigit()]
        speed = speed_mph(tags.get('maxspeed'))
        if lanes_speed and (max(lanes or [0]) >= MIN_PAVED_LANES
                            or (speed is not None and speed >= MIN_PAVED_SPEED_MPH)):
            return WaySurface('paved', True, 'rule5')
    return WaySurface('unknown')


def way_results(ways, *, rule5=RULE5_ENABLED, lanes_speed=RULE5_LANES_SPEED_ENABLED,
                inheritance=INHERITANCE_ENABLED, tertiary_prior=TERTIARY_PRIOR_PAVED):
    results = [classify_way(w['tags'], rule5=rule5, lanes_speed=lanes_speed,
                            tertiary_prior=tertiary_prior) for w in ways]
    known = sum(max(0, w['length_m']) for w, result in zip(ways, results) if result.surface != 'unknown')
    paved = sum(max(0, w['length_m']) for w, result in zip(ways, results) if result.surface == 'paved')
    # One pass from the known evidence, with no recursive amplification.
    if inheritance and known > 0 and paved / known >= INHERIT_PAVED_SHARE:
        results = [WaySurface('paved', True, 'inheritance') if r.surface == 'unknown' else r for r in results]
    return results


def classify_path(ways, **policy):
    """Summarize source-way projected lengths; zero-length provenance has no vote."""
    results = way_results(ways, **policy)
    lengths = {key: 0.0 for key in ('paved', 'unpaved', 'unknown')}
    assumed = False
    for way, result in zip(ways, results):
        length = max(0.0, float(way['length_m']))
        lengths[result.surface] += length
        assumed |= length > 0 and result.surface == 'paved' and result.assumed
    total = sum(lengths.values())
    shares = {key: length / total if total else float(key == 'unknown') for key, length in lengths.items()}
    if shares['paved'] == 1:
        surface_class = 'paved'
    elif shares['unpaved'] == 1:
        surface_class = 'unpaved'
    elif shares['unknown'] == 1:
        surface_class = 'unknown'
    elif (shares['paved'] > 0 and shares['unpaved'] < PAVED_ONLY_UNPAVED_LIMIT
          and shares['unknown'] < PAVED_ONLY_UNKNOWN_LIMIT):
        surface_class = 'mostly_paved'
    else:
        surface_class = 'mixed'
    return {'surface_class': surface_class, **{key + '_share': value for key, value in shares.items()},
            'surface_assumed': bool(assumed)}


def paved_only(summary):
    return (summary['surface_class'] in {'paved', 'mostly_paved'}
            and summary['unpaved_share'] < PAVED_ONLY_UNPAVED_LIMIT
            and summary['unknown_share'] < PAVED_ONLY_UNKNOWN_LIMIT)
