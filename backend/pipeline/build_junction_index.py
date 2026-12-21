#!/usr/bin/env python3
"""Build a topology-only junction/way-flag index from a local full OSM PBF.

Listing eligibility is intentionally separate: unnamed, service and residential
roads still form junctions. Tracks are included as physical drivable junctions;
footways/cycleways/steps are excluded. No roads are fetched over the network.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess

DRIVABLE = ('motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified',
            'residential', 'living_street', 'service', 'track', 'road',
            'motorway_link', 'trunk_link', 'primary_link', 'secondary_link', 'tertiary_link')


def add_way(conn, feature):
    tags = feature.get('properties') or {}
    if tags.get('highway') not in DRIVABLE:
        return False
    nodes = tags.get('@way_nodes')
    coordinates = feature.get('geometry', {}).get('coordinates', [])
    if not nodes or len(nodes) != len(coordinates):
        raise ValueError('Topology export must carry aligned OSM node IDs')
    way_id = int(str(feature['id']).removeprefix('w'))
    conn.executemany('insert or ignore into nodes values (?,?,?)',
                     [(int(n), float(p[0]), float(p[1])) for n, p in zip(nodes, coordinates)])
    conn.executemany('insert or ignore into edges values (?,?)',
                     [tuple(sorted((int(a), int(b)))) for a, b in zip(nodes, nodes[1:]) if a != b])
    conn.executemany('insert or ignore into memberships values (?,?)', [(int(n), way_id) for n in nodes])
    oneway = tags.get('oneway', 'yes' if tags.get('junction') == 'roundabout' else '')
    conn.execute('insert or replace into way_flags values (?,?,?)', (way_id, tags['highway'], str(oneway)))
    return True


def create_tables(conn):
    conn.executescript('''
      create table nodes (id integer primary key, lon real not null, lat real not null);
      create table edges (a integer, b integer, primary key(a,b)) without rowid;
      create table memberships (node integer, way integer, primary key(node,way)) without rowid;
      create table way_flags (way_id integer primary key, highway text, oneway text);
    ''')


def finish_index(conn):
    conn.executescript('''
      create table junctions as
      with adjacent as (select a as node,b as neighbour from edges union all select b,a from edges),
           degrees as (select node,count(*) as degree from adjacent group by node),
           ways as (select node,count(*) as way_count from memberships group by node)
      select n.id,n.lon,n.lat,d.degree,w.way_count from nodes n
      join degrees d on d.node=n.id join ways w on w.node=n.id
      where d.degree>=3 and w.way_count>=2;
      create index junction_position_idx on junctions(lon,lat);
    ''')
    stats = {'nodes': conn.execute('select count(*) from nodes').fetchone()[0],
             'unique_edges': conn.execute('select count(*) from edges').fetchone()[0],
             'ways': conn.execute('select count(*) from way_flags').fetchone()[0],
             'junctions': conn.execute('select count(*) from junctions').fetchone()[0],
             'service_ways': conn.execute("select count(*) from way_flags where highway='service'").fetchone()[0]}
    # Only the small consumer index survives; the full export remains local for audit plots.
    conn.executescript('drop table nodes; drop table edges; drop table memberships;')
    conn.commit()
    conn.execute('vacuum')
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pbf', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit('Refusing to overwrite an existing topology index')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    extract = args.output.with_suffix('.drivable.osm.pbf')
    exported = args.output.with_suffix('.geojsonseq')
    subprocess.run(['osmium', 'tags-filter', str(args.pbf), 'w/highway='+','.join(DRIVABLE),
                    '-o', str(extract)], check=True)
    subprocess.run(['osmium', 'export', str(extract), '--add-unique-id=type_id',
                    '--attributes=way_nodes', '--geometry-types=linestring',
                    '-f', 'geojsonseq', '-o', str(exported)], check=True)
    with sqlite3.connect(args.output) as conn:
        conn.execute('pragma journal_mode=wal')
        conn.execute('pragma synchronous=normal')
        create_tables(conn)
        count = 0
        with exported.open() as handle:
            for line in handle:
                count += add_way(conn, json.loads(line.strip().lstrip('\x1e')))
                if count % 10000 == 0:
                    conn.commit()
        conn.commit()
        stats = finish_index(conn)
        stats.update(source_pbf=args.pbf.name, source_sha256=hashlib.sha256(args.pbf.read_bytes()).hexdigest(),
                     drivable_classes=list(DRIVABLE), index_bytes=args.output.stat().st_size)
        conn.execute('create table metadata (key text primary key,value text)')
        conn.execute('insert into metadata values (?,?)', ('source', json.dumps(stats)))
        conn.commit()
    args.output.with_suffix('.report.json').write_text(json.dumps(stats, indent=2)+'\n')
    print(json.dumps(stats, indent=2))


if __name__ == '__main__':
    main()
