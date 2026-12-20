import json
import itertools
import os
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import LineString, MultiLineString, mapping

sys.path.insert(0, os.path.dirname(__file__))

from pipeline import build_precomputed_roads as builder


WAY_IDS = itertools.count(1)
NODE_IDS = {}


def feature(geometry, **properties):
    way_id = properties.pop("way_id", next(WAY_IDS))
    nodes = properties.pop("nodes", None)
    if nodes is None and geometry is not None:
        lines = list(geometry.geoms) if isinstance(geometry, MultiLineString) else [geometry]
        nodes = []
        for line in lines:
            for coord in line.coords:
                if coord not in NODE_IDS:
                    NODE_IDS[coord] = len(NODE_IDS) + 1
                nodes.append(NODE_IDS[coord])
    properties["@way_nodes"] = nodes or [1000001, 1000002]

    return {
        "type": "Feature",
        "id": f"w{way_id}",
        "properties": properties,
        "geometry": mapping(geometry) if geometry is not None else None,
    }


def write_geojsonseq(path: Path, features: list[dict]):
    with path.open("w", encoding="utf-8") as handle:
        for item in features:
            handle.write(json.dumps(item))
            handle.write("\n")


class StreamingBuilderTest(unittest.TestCase):
    def test_streaming_builder_keeps_disconnected_same_name_components(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            input_path = temp_path / "roads.geojsonseq"
            output_path = temp_path / "roads.parquet"
            work_db = temp_path / "work.sqlite"
            write_geojsonseq(
                input_path,
                [
                    feature(LineString([(-107.0, 38.0), (-107.01, 38.01)]), name="Main Street", highway="primary"),
                    feature(LineString([(-80.0, 35.0), (-80.01, 35.01)]), name="Main Street", highway="primary"),
                ],
            )

            read_count, kept_count, written_count = builder.build_streaming_roads(
                input_path,
                output_path,
                {"primary"},
                1.0,
                "US",
                work_db,
                row_group_size=1,
                progress_interval=0,
            )

            roads = gpd.read_parquet(output_path)
            self.assertEqual(read_count, 2)
            self.assertEqual(kept_count, 2)
            self.assertEqual(written_count, 2)
            self.assertEqual(len(roads), 2)
            self.assertEqual(set(roads["road_name"]), {"Main Street"})
            self.assertEqual(set(roads["region"]), {"US"})
            self.assertTrue((roads["length_m"] > 0).all())
            self.assertEqual(roads.crs.to_epsg(), 4326)

    def test_streaming_builder_filters_and_handles_refs_lists_and_multilines(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            input_path = temp_path / "roads.geojsonseq"
            output_path = temp_path / "roads.parquet"
            work_db = temp_path / "work.sqlite"
            write_geojsonseq(
                input_path,
                [
                    feature(
                        MultiLineString(
                            [
                                [(-107.0, 38.0), (-107.01, 38.01)],
                                [(-107.01, 38.01), (-107.02, 38.02)],
                            ]
                        ),
                        ref="CO 92",
                        highway=["service", "secondary"],
                    ),
                    feature(LineString([(-107.0, 39.0), (-107.01, 39.01)]), name="", highway="primary"),
                    feature(LineString([(-107.0, 40.0), (-107.01, 40.01)]), name="Trail", highway="path"),
                    feature(None, name="Missing Geometry", highway="primary"),
                ],
            )

            _, kept_count, written_count = builder.build_streaming_roads(
                input_path,
                output_path,
                {"secondary", "primary"},
                1.0,
                "US",
                work_db,
                row_group_size=100,
                progress_interval=0,
            )

            roads = gpd.read_parquet(output_path)
            self.assertEqual(kept_count, 2)
            self.assertEqual(written_count, 1)
            self.assertEqual(len(roads), 1)
            self.assertEqual(roads.iloc[0]["road_name"], "CO 92")
            self.assertEqual(roads.iloc[0]["highway"], "secondary")

    def build_features(self, features, highways=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_geojsonseq(root / "roads.geojsonseq", features)
            builder.build_streaming_roads(root / "roads.geojsonseq", root / "roads.parquet",
                                          set(highways or builder.DEFAULT_HIGHWAYS), 1.0, "CO",
                                          root / "work.sqlite", 2, 0)
            return gpd.read_parquet(root / "roads.parquet")

    def test_class_change_normalization_and_vertex_move_preserve_both_ids(self):
        def inputs(middle):
            return [feature(LineString([(-105, 39), middle]), name="  Canyon ROAD ", highway="primary",
                            way_id=101, nodes=[1, 2]),
                    feature(LineString([middle, (-105.02, 39.02)]), name="canyon road", highway="secondary",
                            way_id=102, nodes=[2, 3])]
        first = self.build_features(inputs((-105.01, 39.01)))
        second = self.build_features(list(reversed(inputs((-105.01, 39.01)))))
        moved = self.build_features(inputs((-105.011, 39.009)))
        self.assertEqual(len(first), 1)
        for frame in [second, moved]:
            self.assertEqual(first.iloc[0].path_id, frame.iloc[0].path_id)
            self.assertEqual(first.iloc[0].stretch_id, frame.iloc[0].stretch_id)
        self.assertEqual(first.iloc[0].stretch_id, first.iloc[0].path_id)
        self.assertEqual(list(first.iloc[0].way_ids), [101, 102])

    def test_branched_component_keeps_paths_parent_and_length(self):
        features = [feature(LineString([(-105, 39), (-105.01, 39.01)]), name="T", highway="primary", way_id=1, nodes=[1, 2]),
                    feature(LineString([(-105.01, 39.01), (-105.02, 39.02)]), name="T", highway="secondary", way_id=2, nodes=[2, 3]),
                    feature(LineString([(-105.01, 39.01), (-105.02, 39.01)]), name="T", highway="tertiary", way_id=3, nodes=[2, 4])]
        roads = self.build_features(features)
        self.assertEqual(len(roads), 3)
        self.assertEqual(roads.stretch_id.nunique(), 1)
        self.assertEqual(roads.path_id.nunique(), 3)
        self.assertEqual(list(roads.path_index), [1, 2, 3])
        self.assertEqual(list(roads.path_count), [3, 3, 3])
        projected = gpd.GeoSeries(
            [LineString(f["geometry"]["coordinates"]) for f in features], crs=4326).to_crs(3857)
        self.assertAlmostEqual(roads.length_m.sum(), projected.length.sum(), delta=1)
        rerun = self.build_features(list(reversed(features)))
        self.assertEqual(list(roads.path_id), list(rerun.path_id))
        # Move the junction while retaining its OSM node identity on each incident way.
        moved = json.loads(json.dumps(features))
        for item in moved:
            item["geometry"]["coordinates"] = [([-105.011, 39.009] if point == [-105.01, 39.01] else point)
                                                   for point in item["geometry"]["coordinates"]]
        adjusted = self.build_features(moved)
        self.assertEqual(set(roads.path_id), set(adjusted.path_id))
        self.assertEqual(set(roads.stretch_id), set(adjusted.stretch_id))

    def test_geometric_crossing_without_shared_nodes_is_disconnected(self):
        roads = self.build_features([
            feature(LineString([(-105.01, 39), (-104.99, 39)]), name="Crossing", highway="primary", way_id=11, nodes=[1, 2]),
            feature(LineString([(-105, 38.99), (-105, 39.01)]), name="Crossing", highway="primary", way_id=12, nodes=[3, 4])])
        self.assertEqual(len(roads), 2)
        self.assertEqual(roads.stretch_id.nunique(), 2)

    def node_fixture(self, coordinates, ways):
        return [feature(LineString([coordinates[node] for node in nodes]),
                        name="Test Canyon Road", highway="secondary", way_id=way_id, nodes=nodes)
                for way_id, nodes in enumerate(ways, 101)]

    def coincident_node_fixture(self, moved=False):
        coordinates = {
            1: (-105.40, 39.70), 2: (-105.38, 39.70),
            3: (-105.39, 39.71), 4: (-105.39, 39.7101 if moved else 39.71),
            5: (-105.41, 39.69), 6: (-105.37, 39.69),
        }
        return self.node_fixture(coordinates, [[1, 2], [1, 3], [2, 4], [1, 5], [2, 6]])

    def test_distinct_coincident_node_ids_do_not_join_paths(self):
        roads = self.build_features(self.coincident_node_fixture())
        self.assertEqual(roads.stretch_id.nunique(), 1)
        self.assertEqual({tuple(ids) for ids in roads.way_ids}, {(101,), (102,), (103,), (104,), (105,)})
        self.assertEqual(len(roads), 5)

    def test_moving_a_coincident_vertex_preserves_path_membership_and_ids(self):
        before = self.build_features(self.coincident_node_fixture())
        after = self.build_features(self.coincident_node_fixture(moved=True))
        def identities(frame):
            return {tuple(row.way_ids): (row.stretch_id, row.path_id) for _, row in frame.iterrows()}
        self.assertEqual(identities(before), identities(after))

    def test_overlapping_geometry_keeps_separate_way_provenance(self):
        coordinates = {
            1: (-105.40, 39.70), 2: (-105.39, 39.70), 3: (-105.38, 39.71),
            4: (-105.39, 39.70), 5: (-105.38, 39.69), 6: (-105.41, 39.70),
        }
        features = self.node_fixture(coordinates, [[1, 2, 3], [1, 4, 5], [1, 6]])
        roads = self.build_features(features)
        self.assertEqual(roads.stretch_id.nunique(), 1)
        self.assertEqual({tuple(ids) for ids in roads.way_ids}, {(101,), (102,), (103,)})
        self.assertTrue(roads.is_valid.all())
        source = gpd.GeoSeries([LineString(item["geometry"]["coordinates"]) for item in features], crs=4326)
        self.assertAlmostEqual(roads.length_m.sum(), source.to_crs(3857).length.sum(), delta=1)

    def test_topology_cycle_preserves_every_way_once(self):
        coordinates = {1: (-105.4, 39.7), 2: (-105.39, 39.71), 3: (-105.38, 39.7)}
        features = self.node_fixture(coordinates, [[1, 2], [2, 3], [3, 1]])
        roads = self.build_features(features)
        self.assertEqual(len(roads), 1)
        self.assertEqual(list(roads.iloc[0].way_ids), [101, 102, 103])
        self.assertEqual(roads.iloc[0].path_id, roads.iloc[0].stretch_id)
        self.assertTrue(roads.iloc[0].geometry.is_closed)
        self.assertTrue(roads.iloc[0].geometry.is_valid)
        reversed_features = json.loads(json.dumps(list(reversed(features))))
        for item in reversed_features:
            item["properties"]["@way_nodes"].reverse()
            item["geometry"]["coordinates"].reverse()
        reverse = self.build_features(reversed_features)
        self.assertEqual(roads.iloc[0].path_id, reverse.iloc[0].path_id)
        self.assertAlmostEqual(roads.iloc[0].length_m, reverse.iloc[0].length_m, delta=1)

    def test_interior_shared_node_connects_parent_without_splitting_through_way(self):
        coordinates = {1: (-105.4, 39.7), 2: (-105.39, 39.7), 3: (-105.38, 39.7), 4: (-105.39, 39.71)}
        roads = self.build_features(self.node_fixture(coordinates, [[1, 2, 3], [2, 4]]))
        self.assertEqual(roads.stretch_id.nunique(), 1)
        self.assertEqual({tuple(ids) for ids in roads.way_ids}, {(101,), (102,)})

    def connector_fixture(self, offset=0):
        coordinates = {1: (-105.43, 39.7), 2: (-105.42, 39.7),
                       3: (-105.42 + offset, 39.7), 4: (-105.41, 39.7)}
        return self.node_fixture(coordinates, [[1, 2], [2, 3], [3, 4]])

    def test_zero_length_connector_retains_topology_and_provenance(self):
        roads = self.build_features(self.connector_fixture())
        self.assertEqual(len(roads), 1)
        self.assertEqual(list(roads.iloc[0].way_ids), [101, 102, 103])
        raw = json.loads(roads.iloc[0].properties)["way_attributes"]
        connector = next(item for item in raw if item["way_id"] == 102)
        self.assertEqual(connector["length_m"], 0)
        self.assertEqual(connector["length_share"], 0)
        self.assertTrue(roads.iloc[0].geometry.is_valid)

    def test_zero_length_connector_becoming_nonzero_preserves_both_ids(self):
        before = self.build_features(self.connector_fixture())
        moved = self.build_features(self.connector_fixture(.0001))
        self.assertEqual(list(before.stretch_id), list(moved.stretch_id))
        self.assertEqual(list(before.path_id), list(moved.path_id))
        self.assertEqual(list(moved.iloc[0].way_ids), [101, 102, 103])

    def test_zero_length_attribute_has_zero_aggregate_weight(self):
        features = self.connector_fixture()
        features[1]["properties"].update(maxspeed="55 mph", lanes="1")
        features[0]["properties"]["lanes"] = "2"
        row = self.build_features(features).iloc[0]
        self.assertTrue(pd.isna(row.maxspeed_mph))
        self.assertEqual(row.lanes_min, 2)
        self.assertEqual(row.lanes_max, 2)

    def test_wholly_zero_length_component_is_explicitly_reported(self):
        features = self.node_fixture({1: (-105.4, 39.7), 2: (-105.4, 39.7)}, [[1, 2]])
        with self.assertLogs("build_precomputed_roads", level="WARNING") as logs:
            roads = self.build_features(features)
        self.assertEqual(len(roads), 0)
        self.assertIn("Skipping degenerate path", "\n".join(logs.output))
        self.assertIn("101", "\n".join(logs.output))

    def test_raw_attributes_and_length_weighted_speed(self):
        roads = self.build_features([
            feature(LineString([(-105, 39), (-105.01, 39)]), name="Tags", highway="secondary", way_id=21, nodes=[1, 2],
                    ref="CO 1", lanes="2", maxspeed="50 mph", surface="asphalt", seasonal="yes", **{"access:conditional": "no @ (winter)"}),
            feature(LineString([(-105.01, 39), (-105.03, 39)]), name="Tags", highway="primary", way_id=22, nodes=[2, 3],
                    ref="CO 1", lanes="3;4", maxspeed="80", tracktype="grade1", smoothness="good")])
        row = roads.iloc[0]
        self.assertEqual(row.highway_dominant, "primary")
        self.assertEqual(row.ref, "CO 1")
        self.assertEqual(row.lanes_min, 2)
        self.assertEqual(row.lanes_max, 4)
        self.assertAlmostEqual(row.maxspeed_mph, (50 + 2 * 80 / 1.609344) / 3)
        raw = json.loads(row.properties)["way_attributes"]
        self.assertAlmostEqual(sum(item["length_share"] for item in raw), 1)
        self.assertEqual(raw[0]["tags"]["surface"], "asphalt")
        self.assertIn("access:conditional", raw[0]["tags"])
        self.assertEqual(raw[1]["tags"]["smoothness"], "good")

    def test_unclassified_included_private_and_tracks_excluded(self):
        roads = self.build_features([
            feature(LineString([(-105, 39), (-105.01, 39.01)]), name="Public", highway="unclassified"),
            feature(LineString([(-105, 39), (-105.01, 39.01)]), name="Private", highway="primary", access="private"),
            feature(LineString([(-105, 39), (-105.01, 39.01)]), name="Track", highway="track")],
            highways=[*builder.DEFAULT_HIGHWAYS, "track"])
        self.assertEqual(list(roads.road_name), ["Public"])

    def test_missing_osm_identity_fails_with_reexport_instruction(self):
        item = feature(LineString([(-105, 39), (-105.01, 39.01)]), name="Missing", highway="primary")
        item.pop("id")
        with self.assertRaisesRegex(ValueError, "add-unique-id"):
            self.build_features([item])

    def test_streaming_builder_reports_invalid_geojsonseq_line(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            input_path = temp_path / "roads.geojsonseq"
            output_path = temp_path / "roads.parquet"
            work_db = temp_path / "work.sqlite"
            input_path.write_text("{not json}\n", encoding="utf-8")

            with self.assertRaises(ValueError):
                builder.build_streaming_roads(
                    input_path,
                    output_path,
                    {"primary"},
                    1.0,
                    "US",
                    work_db,
                    row_group_size=100,
                    progress_interval=0,
                )


if __name__ == "__main__":
    unittest.main()
