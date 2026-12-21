#!/usr/bin/env python3
"""Evaluate P1b additions leave-one-out per source way, without DB access.

Each target way's surface is masked; all neighbours keep their evidence. Counts
and lengths cover only pipeline-kept named/ref paths, not all Colorado OSM ways.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys

import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import surface

ELIGIBLE = ('tertiary', 'unclassified')


def addition_eval(rows, addition, *, rule5=False, lanes_speed=False):
    metrics = {key: defaultdict(float) for key in ('combined', *ELIGIBLE)}
    for row in rows:
        ways = row['ways']
        groups = defaultdict(list)
        initial = [surface.classify_way(w['tags'], rule5=rule5, lanes_speed=lanes_speed) for w in ways]
        known = sum(w['length_m'] for w, r in zip(ways, initial) if r.surface != 'unknown')
        paved = sum(w['length_m'] for w, r in zip(ways, initial) if r.surface == 'paved')
        for index, way in enumerate(ways):
            if way['tags'].get('highway') in ELIGIBLE and surface.tag(way['tags'].get('surface')):
                groups[way['way_id']].append(index)
        for indices in groups.values():
            # Mask the entire source way, including all of its parts in this path.
            target_ids = {ways[i]['way_id'] for i in indices}
            masked_indices = [i for i, w in enumerate(ways) if w['way_id'] in target_ids]
            remaining_known, remaining_paved = known, paved
            predictions = {}
            for i in masked_indices:
                way = ways[i]
                tags = {k: v for k, v in way['tags'].items() if k != 'surface'}
                base = surface.classify_way(tags, rule5=rule5 if addition == 'inheritance' else False,
                                            lanes_speed=lanes_speed)
                prediction = (surface.classify_way(tags, rule5=True, lanes_speed=lanes_speed)
                              if addition == 'rule5' else base)
                predictions[i] = prediction
                remaining_known -= way['length_m'] if initial[i].surface != 'unknown' else 0
                remaining_paved -= way['length_m'] if initial[i].surface == 'paved' else 0
                remaining_known += way['length_m'] if base.surface != 'unknown' else 0
                remaining_paved += way['length_m'] if base.surface == 'paved' else 0
            for i in indices:
                way = ways[i]
                result = predictions[i]
                if addition == 'rule5':
                    upgraded = result.reason == 'rule5'
                elif addition == 'inheritance':
                    upgraded = (result.surface == 'unknown' and remaining_known > 0
                                and remaining_paved / remaining_known >= surface.INHERIT_PAVED_SHARE)
                else:
                    upgraded = False
                predicted = 'paved' if upgraded else result.surface
                truth = surface.is_paved_surface(way['tags']['surface'])
                for key in ('combined', way['tags']['highway']):
                    m = metrics[key]
                    length = way['length_m']
                    m['held_out_length_m'] += length
                    m['held_out_way_parts'] += 1
                    if truth:
                        m['truly_paved_length_m'] += length
                        m['paved_lost_unknown_m'] += length if predicted == 'unknown' else 0
                    if upgraded:
                        m['upgraded_length_m'] += length
                        m['dirt_upgraded_m'] += length if not truth else 0
    for m in metrics.values():
        denominator = m.get('upgraded_length_m', 0)
        m['dirt_leakage'] = m.get('dirt_upgraded_m', 0) / denominator if denominator else None
        m['paved_lost_unknown_share'] = (m.get('paved_lost_unknown_m', 0) / m['truly_paved_length_m']
                                         if m.get('truly_paved_length_m') else None)
        m['passes'] = not denominator or m['dirt_leakage'] <= surface.DIRT_LEAKAGE_LIMIT
    return {'addition': addition, 'lanes_speed': lanes_speed, 'neighbour_rule5': rule5,
            'metrics': metrics, 'passes': all(m['passes'] for m in metrics.values())}


def length_report(rows, policy):
    result = defaultdict(float)
    by_class = defaultdict(lambda: defaultdict(float))
    result['untagged_tertiary_won_back_m'] = 0.0
    result['tertiary_hidden_m'] = 0.0
    for row in rows:
        summary = surface.classify_path(row['ways'], **policy)
        base_results = surface.way_results(row['ways'])
        selected = surface.way_results(row['ways'], **policy)
        for way, base, chosen in zip(row['ways'], base_results, selected):
            length = way['length_m']
            result['total_length_m'] += length
            if not surface.paved_only(summary):
                result['paved_only_hidden_length_m'] += length
            highway = way['tags'].get('highway')
            by_class[highway]['length_m'] += length
            if not surface.paved_only(summary):
                by_class[highway]['hidden_m'] += length
            if not surface.tag(way['tags'].get('surface')):
                by_class[highway]['surface_untagged_m'] += length
            if highway in ELIGIBLE:
                result[highway + '_length_m'] += length
                if highway == 'tertiary' and not surface.paved_only(summary):
                    result['tertiary_hidden_m'] += length
                if not surface.tag(way['tags'].get('surface')):
                    result[highway + '_untagged_m'] += length
                    if highway == 'tertiary':
                        if not surface.paved_only(summary):
                            result['untagged_tertiary_hidden_m'] += length
                        if base.surface == 'unknown' and chosen.surface == 'paved':
                            result['untagged_tertiary_won_back_m'] += length
    result['paved_only_hidden_share'] = (result['paved_only_hidden_length_m'] / result['total_length_m']
                                          if result['total_length_m'] else None)
    for highway in ELIGIBLE:
        denominator = result[highway + '_length_m']
        result[highway + '_untagged_share'] = result[highway + '_untagged_m'] / denominator if denominator else None
    result['paved_only_hidden_projected_km'] = result['paved_only_hidden_length_m'] / 1000
    result['untagged_tertiary_hidden_projected_km'] = result['untagged_tertiary_hidden_m'] / 1000
    result['untagged_tertiary_won_back_projected_km'] = result['untagged_tertiary_won_back_m'] / 1000
    result['tertiary_hidden_projected_km'] = result['tertiary_hidden_m'] / 1000
    for values in by_class.values():
        values['hidden_m'] = values.get('hidden_m', 0.0)
        values['hidden_projected_km'] = values['hidden_m'] / 1000
        values['kept_projected_km'] = values['length_m'] / 1000
        values['hidden_share'] = values['hidden_m'] / values['length_m'] if values['length_m'] else 0
    result['by_highway_class'] = dict(by_class)
    result['residential_hidden_projected_km'] = by_class['residential']['hidden_projected_km']
    return dict(result)


def masked_tertiary_prior(rows):
    """Report the former rule-4 diagnostic with its explicit selection bias."""
    called = dirt = 0.0
    for row in rows:
        for way in row['ways']:
            tags = way['tags']
            if tags.get('highway') != 'tertiary' or not surface.tag(tags.get('surface')):
                continue
            prediction = surface.classify_way({k: v for k, v in tags.items() if k != 'surface'},
                                               tertiary_prior=True)
            if prediction.surface == 'paved':
                called += way['length_m']
                dirt += way['length_m'] if not surface.is_paved_surface(tags['surface']) else 0
    return {'called_paved_m': called, 'dirt_called_paved_m': dirt,
            'dirt_leakage': dirt / called if called else None,
            'gated': False, 'enabled_in_shipping_policy': surface.TERTIARY_PRIOR_PAVED,
            'caveat': 'masking tagged dirt does not estimate dirt in the untagged population'}


def evaluate(rows):
    broad = addition_eval(rows, 'rule5', lanes_speed=True)
    tightened = addition_eval(rows, 'rule5', lanes_speed=False)
    selected_rule5 = broad['passes'] or tightened['passes']
    selected_lanes = broad['passes']
    inherited = addition_eval(rows, 'inheritance', rule5=selected_rule5, lanes_speed=selected_lanes)
    policy = {'rule5': selected_rule5, 'lanes_speed': selected_lanes,
              'inheritance': inherited['passes']}
    return {'method': 'leave one source way out in each path; mask surface only, preserve neighbour tags',
            'gate': 'each highway and combined, <=5% dirt among length upgraded by each addition',
            'selection_bias': 'tagged roads are not a random sample of untagged roads',
            'tertiary_prior_paved': surface.TERTIARY_PRIOR_PAVED,
            'rule5_broad': broad, 'rule5_tightened': tightened, 'inheritance': inherited,
            'shipping_off_holdout': addition_eval(rows, 'baseline'),
            'former_tertiary_prior_diagnostic': masked_tertiary_prior(rows),
            'selected_policy': policy, 'lengths': length_report(rows, policy)}


def read_rows(path):
    rows = pq.read_table(path, columns=['path_id', 'road_name', 'ref', 'properties']).to_pylist()
    for row in rows:
        row['ways'] = json.loads(row.pop('properties'))['way_attributes']
    return rows


def named_check(rows):
    fixture_path = Path(__file__).resolve().parents[1] / 'fixtures/surface_colorado.json'
    fixture = json.loads(fixture_path.read_text())
    actual = {row['path_id']: row for row in rows}
    checks = []
    cottonwood_classes = []
    for expected in fixture['rows']:
        row = actual.get(expected['path_id'])
        summary = surface.classify_path(row['ways']) if row else None
        want = expected['expected_paved_only']
        passed = row is not None and (want is None or surface.paved_only(summary) == want)
        if expected['case'] == 'Cottonwood Pass Road' and summary:
            cottonwood_classes.append(summary['surface_class'])
        checks.append({'case': expected['case'], 'path_id': expected['path_id'],
                       'summary': summary, 'expected_paved_only': want, 'passed': passed})
    rollins = not any(row['road_name'] == 'Rollins Pass Road' for row in rows)
    checks.append({'case': 'Rollins Pass Road', 'passed': rollins,
                   'note': '15 source ways are highway=track and excluded upstream; not asserted paved'})
    checks.append({'case': 'Cottonwood split/mixed',
                   'passed': 'mixed' in cottonwood_classes and 'paved' in cottonwood_classes})
    # Expose the distinction between the named mainline and any dirt ref aliases.
    aliases = [{'road_name': row['road_name'], 'path_id': row['path_id'],
                'summary': surface.classify_path(row['ways'])} for row in rows
               if 'CO 72' in (row.get('ref') or '').split(';')
               and not surface.paved_only(surface.classify_path(row['ways']))]
    return {'passed': all(c['passed'] for c in checks), 'checks': checks,
            'CO72_ref_aliases_hidden_by_explicit_evidence': aliases,
            'scope': fixture['note']}


def markdown_report(report):
    lines = ['# Colorado surface evaluation', '',
             'Lengths are P1 EPSG:3857 projected km on pipeline-kept named/ref roads.', '',
             '| Highway class | Kept km | Hidden km | Hidden share | Surface-untagged km |',
             '| --- | ---: | ---: | ---: | ---: |']
    for highway, values in sorted(report['lengths']['by_highway_class'].items()):
        lines.append(f'| {highway} | {values["kept_projected_km"]:.2f} | '
                     f'{values["hidden_projected_km"]:.2f} | {100 * values["hidden_share"]:.2f}% | '
                     f'{values.get("surface_untagged_m", 0) / 1000:.2f} |')
    lines += ['', 'Residential remains conservative: untagged residential is unknown.',
              'Tertiary prior is disabled. Rule 5 and inheritance ship off after failing',
              'their separate 5% leave-one-way-out gates. Explicit dirt/roughness wins',
              'over the motorway/trunk/primary/secondary class prior, including links.', '',
              'See the sibling JSON report for denominators, per-highway addition',
              'results, paved loss to unknown, named-road gates and source hash.',
              'These hold-out measurements are not live-app leakage estimates.', '']
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    rows = read_rows(args.input)
    report = evaluate(rows)
    report['named_colorado'] = named_check(rows)
    report['configured_policy'] = {'rule5': surface.RULE5_ENABLED,
                                    'lanes_speed': surface.RULE5_LANES_SPEED_ENABLED,
                                    'inheritance': surface.INHERITANCE_ENABLED}
    report.update(input_sha256=hashlib.sha256(args.input.read_bytes()).hexdigest(),
                  input_file=args.input.name, length_units='P1 EPSG:3857 projected metres')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    args.output.with_suffix('.md').write_text(markdown_report(report))
    print(json.dumps({'selected_policy': report['selected_policy'], 'lengths': report['lengths'],
                      'leakage': {key: report[key]['metrics'] for key in
                                  ('rule5_broad', 'rule5_tightened', 'inheritance')}}, indent=2))
    if not report['named_colorado']['passed'] or report['configured_policy'] != report['selected_policy']:
        raise SystemExit('Named-road gate failed or configured upgrades differ from eval selection')


if __name__ == '__main__':
    main()
