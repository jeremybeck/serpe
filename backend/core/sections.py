"""Deterministic section ranges and identity, independent of data formats."""
from collections import Counter
import re

from . import section_config as cfg
from .score_config import METRES_PER_MILE


def safe_cut(position, runs, length):
    """Return a cut touching a <=2 run, with earliest position breaking ties."""
    choices = []
    for start, end, bucket in runs:
        if bucket < cfg.TWISTY_BUCKET:
            candidate = max(start, min(end, position))
            if 0 < candidate < length:
                choices.append(candidate)
    if not choices:
        return None
    chosen = min(choices, key=lambda p: (abs(p-position), p))
    return chosen if abs(chosen-position) <= cfg.MAX_CUT_SHIFT_MI*METRES_PER_MILE else None


def section_ranges(length, intervals, runs):
    """Intervals are ordered (start,end,county-FIPS), covering the whole path."""
    if length < cfg.NO_SPLIT_UNDER_MI*METRES_PER_MILE:
        return [(0., length)], []
    cuts, decisions = [], []
    for left, right in zip(intervals, intervals[1:]):
        if left[2] == right[2]:
            continue
        original = left[1]
        cut = safe_cut(original, runs, length)
        decisions.append({'county_line_m': original, 'cut_m': cut,
                          'from_fips': left[2], 'to_fips': right[2]})
        if cut is not None:
            cuts.append(cut)
    boundaries = [0., *sorted(set(cuts)), length]
    minimum = cfg.MIN_SECTION_MI*METRES_PER_MILE
    # Removing boundaries merges small sections and never creates a new cut.
    while len(boundaries) > 2:
        short = next((i for i in range(len(boundaries)-1)
                      if boundaries[i+1]-boundaries[i] < minimum), None)
        if short is None:
            break
        if short == 0:
            del boundaries[1]
        elif short == len(boundaries)-2:
            del boundaries[-2]
        else:
            # Merge into the longer neighbour; left wins equal lengths.
            left = boundaries[short]-boundaries[short-1]
            right = boundaries[short+2]-boundaries[short+1]
            del boundaries[short if left >= right else short+1]
    for decision in decisions:
        decision['retained'] = decision['cut_m'] in boundaries[1:-1]
    return list(zip(boundaries, boundaries[1:])), decisions


def county_lengths(start, end, intervals):
    lengths = Counter()
    for a, b, fips in intervals:
        overlap = max(0., min(b, end)-max(a, start))
        if overlap:
            lengths[fips] += overlap
    return lengths


def display_ref(ref):
    refs = [re.sub(r'\b(US|I|[A-Z]{2})\s+(\d+)', r'\1-\2', r.strip()) for r in (ref or '').split(';') if r.strip()]
    # P1 retains all refs. The compact subtitle uses the first national/state
    # route ahead of a county alias (e.g. CR70;CO46 -> CO-46).
    routes = [r for r in refs if r.split('-')[0] in {*cfg.STATE_CODES.values(),'US','I'}]
    routes.sort(key=lambda r:0 if r.startswith('I-') else 1 if r.startswith('US-') else 2)
    return (routes or refs or [''])[0]


def section_metadata(path_id, stretch_id, ranges, intervals, counties, name, ref):
    ref = display_ref(ref)
    result, occurrences = [], Counter()
    for start, end in ranges:
        lengths = county_lengths(start, end, intervals)
        dominant = min(lengths, key=lambda k: (-lengths[k], k))
        county = counties[dominant]
        occurrences[dominant] += 1
        suffix = f'-{occurrences[dominant]}' if occurrences[dominant] > 1 else ''
        section_id = path_id if len(ranges) == 1 else f'{path_id}-{dominant}{suffix}'
        state = county['state']
        result.append(dict(section_id=section_id, path_id=path_id,
            parent_stretch_id=stretch_id, section_index=len(result)+1,
            section_count=len(ranges), title=name or ref,
            subtitle=f'{ref+" · " if ref else ""}{county["name"]} Co., {state}',
            counties=sorted(lengths), states=sorted({counties[f]['state'] for f in lengths}),
            dominant_county_fips=dominant, section_start_m=start, section_end_m=end))
    for i, row in enumerate(result):
        row['prev_section_id'] = result[i-1]['section_id'] if i else None
        row['next_section_id'] = result[i+1]['section_id'] if i+1 < len(result) else None
    return result
