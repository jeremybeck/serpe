import streamlit as st
import osmnx as ox
import folium
from streamlit_folium import st_folium
import numpy as np
import matplotlib.cm as cm
import matplotlib.colors as mcolors
from pyproj import Transformer

from fetch_roads import get_graph, get_named_edges, extract_road_geometry
from fractal import resample, sliding_fd, fractal_dim
from discover import discover_top_roads

# Page setup
st.set_page_config(page_title="Serpe Curvature Explorer", layout="wide")
st.title("🌀 Serpe – Road Curvature Explorer & Discover")

# Initialize session state
for key, default in {
    'G': None,
    'edges': None,
    'last_place': None,
    'suggestions': None,
    'window_len': 100
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

# Sidebar: Load roads
st.sidebar.header("🔍 Load Roads")
place = st.sidebar.text_input("Place:", st.session_state.last_place or "Golden, CO, USA")
if st.sidebar.button("Load Roads"):
    G = get_graph(place)
    if G is None:
        st.sidebar.error(f"Could not load network for '{place}'")
    else:
        G = ox.add_edge_speeds(G)
        G = ox.add_edge_travel_times(G)
        st.session_state.G = G
        st.session_state.edges = get_named_edges(G)
        st.session_state.last_place = place
        st.sidebar.success("Road network loaded.")

# Sidebar: Mode selection
st.sidebar.markdown("---")
mode = st.sidebar.radio("Mode:", ["Manual", "Discover"], index=1)  # default to Discover
selected = None

if mode == "Manual":
    edges = st.session_state.edges
    if edges is None:
        st.sidebar.info("Please load roads first.")
    else:
        names = edges['name'].dropna().tolist()
        options = sorted({n for v in names for n in (v if isinstance(v, list) else [v])})
        road = st.sidebar.selectbox("Select road:", options)
        selected = {'road_name': road}

elif mode == "Discover":
    edges = st.session_state.edges
    if edges is None:
        st.sidebar.info("Please load roads first.")
    else:
        min_len = st.sidebar.slider("Min length (mi):", 1.0, 20.0, 5.0)
        min_speed = st.sidebar.slider("Min speed (mph):", 10.0, 80.0, 20.0)
        peak_window = st.sidebar.slider("Peak window (mi):", 0.5, 5.0, 1.0)
        if st.sidebar.button("Discover Top Roads", key="discover_btn"):
            st.session_state.suggestions = discover_top_roads(
                st.session_state.G,
                edges=st.session_state.edges,
                min_len_mi=min_len,
                min_speed_kph=min_speed * 1.60934,
                peak_window_mi=peak_window
            )
        suggestions = st.session_state.suggestions
        if suggestions is None:
            st.sidebar.write("_Click 'Discover Top Roads' to run analysis._")
        elif suggestions.empty:
            st.sidebar.write("_No roads match the criteria._")
        else:
            labels = [
                f"{i+1}: {row['road_name']} — {row['length_mi']:.1f}mi, {row['avg_speed_kph']:.1f}kph, FDovr {row['fd_overall']:.2f}, FDpk {row['fd_peak']:.2f}"
                for i, row in suggestions.iterrows()
            ]
            idx = st.sidebar.selectbox("Top roads:", range(len(labels)), format_func=lambda i: labels[i], key="discover_select")
            road = suggestions.iloc[idx]['road_name']
            selected = {'road_name': road}

# Main: Display selected road
if not selected:
    st.info("Select a road in the sidebar.")
    st.stop()

road = selected['road_name']
edges = st.session_state.edges

# Extract and prepare geometry
geom = extract_road_geometry(st.session_state.G, edges, road)
if geom is None:
    st.error("No geometry found for this road.")
    st.stop()
coords = []
if hasattr(geom, 'geoms'):
    for part in geom.geoms:
        coords.extend(list(part.coords))
else:
    coords.extend(list(geom.coords))
coords = resample(coords, spacing_m=10)

# Coordinate transformers: WGS84 <-> WebMercator (meters)
transform_to_m = Transformer.from_crs("EPSG:4326", "EPSG:3857", always_xy=True)
transform_to_ll = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)

# Create arrays for FD (metric) and display (lat/lon)
coords_ll = coords
coords_m = [transform_to_m.transform(lon, lat) for lon, lat in coords_ll]
xs = np.array([pt[0] for pt in coords_m])
ys = np.array([pt[1] for pt in coords_m])

display_lons = np.array([pt[0] for pt in coords_ll])
display_lats = np.array([pt[1] for pt in coords_ll])

# Compute and show metrics
mask = lambda v: (road in v) if isinstance(v, list) else (v == road)
road_edges = edges[edges['name'].apply(mask) | edges['ref'].apply(mask)]
length_m = road_edges['length'].sum()
length_mi = length_m * 0.000621371
avg_kph = road_edges['speed_kph'].dropna().mean()
avg_mph = avg_kph * 0.621371
time_min = road_edges['travel_time'].sum() / 60.0
st.metric("Length", f"{length_mi:.2f} mi")
st.metric("Avg Speed", f"{avg_mph:.1f} mph")
st.metric("Drive Time", f"{time_min:.1f} min")

# Fractal Dimension
fd_overall = fractal_dim(xs, ys)
st.metric("Overall FD", f"{fd_overall:.3f}")

# Curvature Heatmap
fds, segs = sliding_fd(xs, ys, st.session_state.window_len)
if not fds:
    st.warning("Not enough segments—reduce window or spacing.")
else:
    norm = mcolors.Normalize(vmin=min(fds), vmax=max(fds))
    cmap = cm.plasma
    m = folium.Map(location=[display_lats.mean(), display_lons.mean()], zoom_start=12)
    for seg, fd in zip(segs, fds):
        # reproject segment back to lat/lon for display
        seg_ll = [transform_to_ll.transform(x, y) for x, y in seg]
        folium.PolyLine(
            locations=[(lat, lon) for lon, lat in seg_ll],
            color=mcolors.to_hex(cmap(norm(fd))), weight=4
        ).add_to(m)
    st.subheader("Curvature Heatmap")
    st_folium(m, width=700, height=500)

