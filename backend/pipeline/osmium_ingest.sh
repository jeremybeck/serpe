#!/usr/bin/env bash

set -euo pipefail

DEFAULT_HIGHWAYS="motorway,trunk,primary,secondary,tertiary,residential,unclassified"

usage() {
  cat <<'EOF'
Usage: osmium_ingest.sh --input INPUT_PBF [options]

Filter a raw OSM PBF into drivable road extracts and GeoJSONSeq for Serpe's
road metric pipeline.

Options:
  --input PATH        Raw input .osm.pbf file. Required.
  --output-dir DIR   Directory for generated artifacts. Default: backend/data/osm_pipeline
  --bbox BBOX        Optional clip bbox as min_lon,min_lat,max_lon,max_lat.
  --highways LIST    Comma-separated highway classes.
                     Default: motorway,trunk,primary,secondary,tertiary,residential,unclassified
  -h, --help         Show this help.

Outputs:
  roads_drivable.pbf
  roads_no_tracks.pbf
  roads_clean.pbf
  clipped_roads.pbf, when --bbox is supplied
  roads.geojsonseq
EOF
}

INPUT_PBF=""
OUTPUT_DIR="backend/data/osm_pipeline"
BBOX=""
HIGHWAYS="$DEFAULT_HIGHWAYS"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --input)
      INPUT_PBF="${2:-}"
      shift 2
      ;;
    --output-dir)
      OUTPUT_DIR="${2:-}"
      shift 2
      ;;
    --bbox)
      BBOX="${2:-}"
      shift 2
      ;;
    --highways)
      HIGHWAYS="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$INPUT_PBF" ]]; then
  echo "Missing required --input PATH" >&2
  usage >&2
  exit 2
fi

if [[ ! -f "$INPUT_PBF" ]]; then
  echo "Input PBF does not exist: $INPUT_PBF" >&2
  exit 1
fi

if ! command -v osmium >/dev/null 2>&1; then
  echo "Missing required command: osmium" >&2
  exit 1
fi

mkdir -p "$OUTPUT_DIR"

DRIVABLE_PBF="$OUTPUT_DIR/roads_drivable.pbf"
NO_TRACKS_PBF="$OUTPUT_DIR/roads_no_tracks.pbf"
CLEAN_PBF="$OUTPUT_DIR/roads_clean.pbf"
CLIPPED_PBF="$OUTPUT_DIR/clipped_roads.pbf"
OUTPUT_GEOJSONSEQ="$OUTPUT_DIR/roads.geojsonseq"

echo "Starting OSM ingestion pipeline"
echo "Input: $INPUT_PBF"
echo "Output directory: $OUTPUT_DIR"
echo "Highways: $HIGHWAYS"

echo "Step 1: filtering drivable roads"
osmium tags-filter "$INPUT_PBF" \
  "w/highway=$HIGHWAYS" \
  -o "$DRIVABLE_PBF" \
  --overwrite

echo "Step 2: excluding tracks"
osmium tags-filter -i "$DRIVABLE_PBF" \
  w/highway=track \
  -o "$NO_TRACKS_PBF" \
  --overwrite

echo "Step 3: excluding private roads"
osmium tags-filter -i "$NO_TRACKS_PBF" \
  w/access=private \
  -o "$CLEAN_PBF" \
  --overwrite

FINAL_PBF="$CLEAN_PBF"
if [[ -n "$BBOX" ]]; then
  echo "Step 4: clipping to bbox $BBOX"
  osmium extract \
    -b "$BBOX" \
    "$CLEAN_PBF" \
    -o "$CLIPPED_PBF" \
    --overwrite
  FINAL_PBF="$CLIPPED_PBF"
else
  echo "Step 4: no bbox supplied; skipping clip"
fi

echo "Step 5: exporting GeoJSONSeq from $FINAL_PBF"
osmium export "$FINAL_PBF" \
  --add-unique-id=type_id \
  --attributes=way_nodes \
  --geometry-types=linestring \
  -f geojsonseq \
  -o "$OUTPUT_GEOJSONSEQ" \
  --overwrite

echo "Done"
echo "GeoJSONSeq: $OUTPUT_GEOJSONSEQ"
