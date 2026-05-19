#!/usr/bin/env python3
"""
Test script to validate coordinate transformation and heatmap generation
"""

import numpy as np
import matplotlib.cm as cm
import matplotlib.colors as mcolors
from pyproj import Transformer
from core.fractal import sliding_fd, fractal_dim, sliding_curvature

def test_coordinate_transformation():
    """Test the coordinate transformation process used in heatmap generation"""
    
    # Create a test path with known complexity
    print("=== Testing Coordinate Transformation ===")
    
    # Create a curvy path in Web Mercator coordinates (EPSG:3857)
    # These are roughly in the Golden, CO area
    x_center = -105.2 * 111319.9  # Approximate Web Mercator X
    y_center = 39.7 * 111319.9    # Approximate Web Mercator Y
    
    # Create a path with varying complexity
    n_points = 200
    xs = np.linspace(x_center, x_center + 10000, n_points)
    ys = y_center + 5000 * np.sin(np.linspace(0, 4*np.pi, n_points)) + \
         2000 * np.sin(np.linspace(0, 8*np.pi, n_points))
    
    print(f"Test path: {n_points} points")
    print(f"X range: {xs.min():.0f} to {xs.max():.0f}")
    print(f"Y range: {ys.min():.0f} to {ys.max():.0f}")
    
    # Calculate fractal dimensions
    fd_overall = fractal_dim(xs, ys)
    print(f"Overall FD: {fd_overall:.3f}")
    
    # Test sliding window
    window_len = 30
    fds, segs = sliding_fd(xs, ys, window_len)
    print(f"Sliding window results: {len(fds)} segments")
    print(f"FD range: {min(fds):.3f} to {max(fds):.3f}")
    print(f"Sample FDs: {[f'{fd:.3f}' for fd in fds[:10]]}")
    
    # Test coordinate transformation
    transform_to_ll = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)
    
    # Transform a few sample points
    print("\n=== Coordinate Transformation Test ===")
    for i in range(0, len(xs), 50):
        x, y = xs[i], ys[i]
        lon, lat = transform_to_ll.transform(x, y)
        print(f"Point {i}: EPSG:3857 ({x:.0f}, {y:.0f}) -> EPSG:4326 ({lon:.6f}, {lat:.6f})")
    
    # Test heatmap generation
    print("\n=== Heatmap Generation Test ===")
    
    if fds:
        # Use the same normalization logic as the API
        fd_min = max(1.0, min(fds) - 0.01)
        fd_max = max(fd_min + 0.1, max(fds) + 0.01)
        
        if fd_max - fd_min < 0.1:
            fd_max = fd_min + 0.1
        
        print(f"Color normalization: {fd_min:.3f} to {fd_max:.3f}")
        
        norm = mcolors.Normalize(vmin=fd_min, vmax=fd_max)
        cmap = cm.plasma
        
        # Generate heatmap data
        heatmap_data = []
        for i, (seg, fd) in enumerate(zip(segs, fds)):
            if i % 20 == 0:  # Sample every 20th segment
                seg_ll = [transform_to_ll.transform(x, y) for x, y in seg]
                color = mcolors.to_hex(cmap(norm(fd)))
                heatmap_data.append({
                    'coordinates': [(lat, lon) for lon, lat in seg_ll],
                    'fd': float(fd),
                    'color': color
                })
                print(f"Segment {i}: FD={fd:.3f}, color={color}")
        
        print(f"Generated {len(heatmap_data)} heatmap segments")
        
        # Check color distribution
        colors = [seg['color'] for seg in heatmap_data]
        unique_colors = set(colors)
        print(f"Unique colors: {len(unique_colors)}")
        if len(unique_colors) <= 5:
            print(f"Colors: {list(unique_colors)}")
        
        # Check if colors are too similar
        color_variation = max(fds) - min(fds)
        print(f"FD variation: {color_variation:.3f}")
        if color_variation < 0.05:
            print("WARNING: Very low FD variation - colors will appear similar!")
        elif color_variation < 0.1:
            print("WARNING: Low FD variation - colors may appear similar")
        else:
            print("Good FD variation - colors should be distinct")

def test_straight_road():
    """Test with a very straight road to see the issue"""
    print("\n=== Testing Straight Road ===")
    
    # Create a nearly straight line
    n_points = 100
    xs = np.linspace(0, 10000, n_points)
    ys = np.linspace(0, 100, n_points)  # Very slight curve
    
    fd_overall = fractal_dim(xs, ys)
    print(f"Straight road overall FD: {fd_overall:.3f}")
    
    window_len = 30
    fds, segs = sliding_fd(xs, ys, window_len)
    print(f"Straight road sliding FDs: {len(fds)} segments")
    print(f"FD range: {min(fds):.3f} to {max(fds):.3f}")
    print(f"Sample FDs: {[f'{fd:.3f}' for fd in fds[:10]]}")
    
    # This should show very similar FD values
    fd_variation = max(fds) - min(fds)
    print(f"FD variation: {fd_variation:.3f}")
    if fd_variation < 0.01:
        print("This road will appear as a solid color!")

def test_improved_heatmap():
    """Test the improved heatmap generation with combined FD and curvature"""
    print("\n=== Testing Improved Heatmap Generation ===")
    
    # Create a path with mixed complexity
    n_points = 150
    xs = np.linspace(0, 15000, n_points)
    ys = 1000 * np.sin(np.linspace(0, 3*np.pi, n_points)) + \
         500 * np.sin(np.linspace(0, 6*np.pi, n_points))
    
    print(f"Test path: {n_points} points")
    
    # Calculate metrics
    fd_overall = fractal_dim(xs, ys)
    print(f"Overall FD: {fd_overall:.3f}")
    
    # Test sliding window
    window_len = 30
    fds, segs = sliding_fd(xs, ys, window_len)
    curvatures, _ = sliding_curvature(xs, ys, window_len)
    
    print(f"Sliding window results: {len(fds)} segments")
    print(f"FD range: {min(fds):.3f} to {max(fds):.3f}")
    print(f"Curvature range: {min(curvatures):.6f} to {max(curvatures):.6f}")
    
    if fds and len(fds) == len(curvatures):
        # Test the new combined approach
        fd_norm = (np.array(fds) - min(fds)) / (max(fds) - min(fds) + 1e-8)
        curv_norm = (np.array(curvatures) - min(curvatures)) / (max(curvatures) - min(curvatures) + 1e-8)
        
        # Combined complexity score
        complexity_scores = 0.7 * fd_norm + 0.3 * curv_norm
        
        # Ensure minimum variation
        if max(complexity_scores) - min(complexity_scores) < 0.1:
            position_variation = np.linspace(0, 0.2, len(complexity_scores))
            complexity_scores = complexity_scores + position_variation
            print("Added position-based variation for better color distribution")
        
        print(f"Complexity score range: {min(complexity_scores):.3f} to {max(complexity_scores):.3f}")
        
        # Generate colors
        norm = mcolors.Normalize(vmin=0, vmax=1)
        cmap = cm.plasma
        
        colors = [mcolors.to_hex(cmap(norm(score))) for score in complexity_scores]
        unique_colors = set(colors)
        
        print(f"Generated {len(colors)} colors")
        print(f"Unique colors: {len(unique_colors)}")
        
        # Show sample colors
        for i in range(0, len(colors), 20):
            print(f"Segment {i}: Score={complexity_scores[i]:.3f}, color={colors[i]}")
        
        # Check variation
        score_variation = max(complexity_scores) - min(complexity_scores)
        print(f"Score variation: {score_variation:.3f}")
        if score_variation < 0.1:
            print("WARNING: Low score variation - colors may appear similar")
        else:
            print("Good score variation - colors should be distinct")

if __name__ == "__main__":
    test_coordinate_transformation()
    test_straight_road()
    test_improved_heatmap()
