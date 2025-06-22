import streamlit as st
import osmnx as ox
import networkx as nx
import folium
from streamlit_folium import st_folium
import numpy as np
from shapely.ops import unary_union
from shapely.geometry import LineString
from itertools import chain
from geopy.distance import geodesic
import matplotlib.cm as cm
import matplotlib.colors as mcolors
import math

# Page configuration
st.set_page_config(page_title="Serpe Curvature Analyzer", layout="wide")
st.title("🌀 Serpe – Road Curvature Explorer")

# Session state initialization
for key, default in {
    'saved_roads': [],
    'G': None,
    'edges': None,
    'last_place': None,
    'window_len': 100
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

# Cached: load graph from place
@st.cache_data
def get_graph(place, dist_m=40000):
    try:
        G = ox.graph_from_address(place, dist=dist_m, dist_type='bbox', network_type='drive')
    except Exception:
        gdf = ox.geocode_to_gdf(place)
        if gdf.empty:
            return None
        poly = gdf.geometry.iloc[0].buffer(dist_m)
        try:
            G = ox.graph_from_polygon(poly, network_type='drive')
        except Exception:
            return None
    return ox.project_graph(G, to_crs='epsg:4326')

# Non-cached helpers
def get_named_edges(G):
    edges = ox.graph_to_gdfs(G, nodes=False)
    edges = edges[edges.geometry.notnull()]
    edges = edges[(edges['name'].notna()) | (edges['ref'].notna())]
    return edges

def extract_coords(G, edges, road_name):
    def match(val):
        if isinstance(val, list): return road_name in val
        return val == road_name
    subset = edges[edges['name'].apply(match) | edges['ref'].apply(match)]
    pairs = [(u, v) for u, v, _ in subset.index]
    nodes = set(chain.from_iterable(pairs))
    sub = G.subgraph(nodes)
    longest, maxlen = [], 0
    for u in nodes:
        for v in nodes:
            if u != v and nx.has_path(sub, u, v):
                path = nx.shortest_path(sub, u, v, weight='length')
                if len(path) > maxlen:
                    maxlen, longest = len(path), path
    coords = []
    if longest:
        for u, v in zip(longest[:-1], longest[1:]):
            data = G[u][v][0]
            geom = data.get('geometry') or LineString([(G.nodes[u]['x'], G.nodes[u]['y']), (G.nodes[v]['x'], G.nodes[v]['y'])])
            coords.extend(geom.coords)
        return coords
    merged = unary_union(subset.geometry.values)
    if hasattr(merged, 'geoms'):
        for g in merged.geoms:
            coords.extend(g.coords)
    else:
        coords.extend(merged.coords)
    return coords

def fractal_dim(xs, ys):
    d = np.hypot(np.diff(xs), np.diff(ys))
    L = d.sum()
    chord = math.hypot(xs[-1]-xs[0], ys[-1]-ys[0])
    return math.log(L/chord)/math.log(2) if L and chord else 1.0

def sliding_fd(xs, ys, w):
    fds, segs = [], []
    for i in range(len(xs) - w + 1):
        sx, sy = xs[i:i + w], ys[i:i + w]
        fds.append(fractal_dim(sx, sy))
        segs.append(list(zip(sx, sy)))
    return fds, segs

# Cached wrapper to speed repeated FD calculations
@st.cache_data(show_spinner=False)
def sliding_fd_cached(xs, ys, w):
    return sliding_fd(xs, ys, w)

@st.cache_data(show_spinner=False)
def sliding_fd_cached(xs, ys, w):
    # Cached version of sliding_fd to speed up repeated calls
    return sliding_fd(xs, ys, w)

def resample(coords, spacing_m=10):
    out=[coords[0]]
    for pt in coords[1:]:
        if geodesic((out[-1][1],out[-1][0]), (pt[1],pt[0])).meters >= spacing_m:
            out.append(pt)
    return out

# Sidebar: load roads
st.sidebar.header("🔍 Load Roads")
place = st.sidebar.text_input("Place:", st.session_state.last_place or "Golden, CO, USA")
window_len = st.sidebar.slider("Window length (# pts):", 20, 200, st.session_state.window_len)
if st.sidebar.button("Load"):
    G_new = get_graph(place)
    if G_new is None:
        st.sidebar.error("Failed to load roads for this place.")
    else:
        st.session_state.G = G_new
        st.session_state.edges = get_named_edges(G_new)
        st.session_state.last_place = place
        st.session_state.window_len = window_len
        st.sidebar.success("Road network loaded.")

# Sidebar: choose loaded vs saved
st.sidebar.markdown("---")
source = st.sidebar.radio("Source:", ["Loaded", "Saved"])
selected_entry = None
if source == "Loaded":
    edges = st.session_state.edges
    if edges is not None:
        names = edges['name'].dropna().tolist()
        road_options = sorted({n for val in names for n in (val if isinstance(val, list) else [val])})
        road = st.sidebar.selectbox("Loaded roads:", road_options)
        selected_entry = {'place': st.session_state.last_place, 'road_name': road}
    else:
        st.sidebar.info("Load roads first.")
else:
    saved = st.session_state.saved_roads
    if saved:
        labels = [f"{i+1}: {e['place']} — {e['road_name']}" for i,e in enumerate(saved)]
        idx = st.sidebar.selectbox("Saved roads:", range(len(labels)), format_func=lambda i: labels[i])
        selected_entry = saved[idx]
    else:
        st.sidebar.info("No saved roads.")

# Main: display selected
if not selected_entry:
    st.info("Select a road source and road in the sidebar.")
    st.stop()

place = selected_entry['place']
road = selected_entry['road_name']
# reload if needed
if st.session_state.last_place != place or st.session_state.G is None:
    G_new = get_graph(place)
    st.session_state.G = G_new
    st.session_state.edges = get_named_edges(G_new)
    st.session_state.last_place = place

edges = st.session_state.edges
coords = extract_coords(st.session_state.G, edges, road)
if not coords:
    st.error("No geometry found for this road.")
    st.stop()
coords = resample(coords, spacing_m=10)
xs, ys = zip(*coords); xs, ys = np.array(xs), np.array(ys)
st.header(f"Road: {road} — {place}")
# metric
fd_all = fractal_dim(xs, ys)
st.metric("Fractal Dimension", f"{fd_all:.3f}")
# full heatmap
fds, segs = sliding_fd_cached(xs, ys, st.session_state.window_len)
if fds:
    norm = mcolors.Normalize(vmin=min(fds), vmax=max(fds))
    cmap = cm.plasma
    m = folium.Map(location=[ys.mean(), xs.mean()], zoom_start=12)
    for seg, fd in zip(segs, fds):
        folium.PolyLine(locations=[(lat, lon) for lon, lat in seg], color=mcolors.to_hex(cmap(norm(fd))), weight=4).add_to(m)
    # zoom to twistiest section if road too big
    if len(coords) > 50:
        thresh = np.mean(fds)
        runs=[]; curr=[]
        for i, val in enumerate(fds):
            if val>thresh: curr.append(segs[i])
            else:
                if curr: runs.append(curr); curr=[]
        if curr: runs.append(curr)
        longest_run = max(runs, key=len)
        pts=[pt for seg in longest_run for pt in seg]
        lons, lats = zip(*pts)
        m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]])
    st.subheader("Curvature Heatmap")
    st_folium(m, width=700, height=500)
else:
    st.warning("Adjust window length.")
# Save button
if st.button("Save this road"):
    st.session_state.saved_roads.append({'place': place, 'road_name': road})
    st.success("Road saved.")
