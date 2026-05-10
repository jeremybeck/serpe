#!/usr/bin/env bash

set -euo pipefail

# ----------------------------
# CONFIG
# ----------------------------
INPUT_PBF="/Users/jmbeck/Desktop/us-west-260426.osm.pbf"

WORKDIR="./osm_pipeline"
mkdir -p "$WORKDIR"

DRIVABLE_PBF="$WORKDIR/roads_drivable.pbf"
NO_TRACKS_PBF="$WORKDIR/roads_no_tracks.pbf"
CLEAN_PBF="$WORKDIR/roads_clean.pbf"
COLORADO_PBF="$WORKDIR/colorado_roads.pbf"

OUTPUT_GEOJSONSEQ="$WORKDIR/roads.geojsonseq"

echo "Starting OSM ingestion pipeline..."

# ----------------------------
# STEP 1: Keep only drivable roads
# ----------------------------
echo "Step 1: Filtering drivable roads..."

osmium tags-filter "$INPUT_PBF" \
  w/highway=motorway,trunk,primary,secondary,tertiary,residential \
  -o "$DRIVABLE_PBF"

# ----------------------------
# STEP 2: Remove tracks (big win for sports car filtering)
# ----------------------------
echo "Step 2: Removing track roads..."

osmium tags-filter -i "$DRIVABLE_PBF" \
  w/highway=track \
  -o "$NO_TRACKS_PBF"

# ----------------------------
# STEP 3: Optional - remove private roads
# ----------------------------
echo "Step 3: Filtering private roads..."

osmium tags-filter -i "$NO_TRACKS_PBF" \
  w/access=private \
  -o "$CLEAN_PBF"

# ----------------------------
# STEP 4: OPTIONAL - clip to Colorado (uncomment if needed)
# ----------------------------
echo "Step 4: (Optional) clipping to Colorado..."

 osmium extract \
   -b -109.1,36.9,-102.0,41.1 \
   "$CLEAN_PBF" \
   -o "$COLORADO_PBF"

# If not clipping, just reuse CLEAN_PBF
FINAL_PBF="$CLEAN_PBF"

# ----------------------------
# STEP 5: Export to GeoJSONSeq (stream-friendly)
# ----------------------------
echo "Step 5: Exporting to GeoJSONSeq..."

osmium export "$FINAL_PBF" \
  -f geojsonseq \
  -o "$OUTPUT_GEOJSONSEQ"

echo "Done!"
echo "Output: $OUTPUT_GEOJSONSEQ"