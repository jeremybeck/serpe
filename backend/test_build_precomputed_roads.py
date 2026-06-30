import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, MultiLineString, mapping

sys.path.insert(0, os.path.dirname(__file__))

from pipeline import build_precomputed_roads as builder


def feature(geometry, **properties):
    return {
        "type": "Feature",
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
