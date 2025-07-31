#!/usr/bin/env python3
"""
Test script to verify peak curvature density captures mixed road characteristics
"""

import numpy as np
from core.fractal import total_absolute_curvature, peak_curvature_density, fractal_dim

def test_mixed_road_characteristics():
    """Test curvature calculations for roads with mixed characteristics"""
    
    print("Testing Peak Curvature Density for Mixed Road Characteristics")
    print("=" * 70)
    
    # Test 1: Road that's half straight, half extremely curvy
    print("\n1. Road: Half straight, half extremely curvy:")
    # First half: straight line
    xs_straight = np.array([0, 50, 100, 150, 200])
    ys_straight = np.array([0, 0, 0, 0, 0])
    # Second half: extremely curvy (tight S-curves)
    xs_curvy = np.array([200, 210, 220, 230, 240, 250, 260, 270, 280, 290, 300])
    ys_curvy = np.array([0, 20, -20, 20, -20, 20, -20, 20, -20, 20, 0])
    
    # Combine the road
    xs = np.concatenate([xs_straight, xs_curvy[1:]])  # Avoid duplicate point
    ys = np.concatenate([ys_straight, ys_curvy[1:]])
    
    curv_avg = total_absolute_curvature(xs, ys)
    curv_peak = peak_curvature_density(xs, ys, window_pts=10)  # Smaller window
    fd = fractal_dim(xs, ys)
    
    print(f"   Road length: ~{np.sqrt(300**2 + 20**2):.0f}m")
    print(f"   Average Curvature Density: {curv_avg:.6f} rad/m")
    print(f"   Peak Curvature Density: {curv_peak:.6f} rad/m")
    print(f"   Fractal Dimension: {fd:.3f}")
    print(f"   Analysis: Peak should be HIGH, average should be MODERATE")
    
    # Debug: Test just the curvy portion
    print(f"   Debug - Just curvy portion:")
    curv_curvy_only = total_absolute_curvature(xs_curvy, ys_curvy)
    print(f"     Curvature of curvy portion only: {curv_curvy_only:.6f} rad/m")
    
    # Debug: Test just the straight portion
    print(f"   Debug - Just straight portion:")
    curv_straight_only = total_absolute_curvature(xs_straight, ys_straight)
    print(f"     Curvature of straight portion only: {curv_straight_only:.6f} rad/m")
    
    # Test 2: Road with gradual curves throughout
    print("\n2. Road: Gradually curvy throughout:")
    xs = np.array([0, 20, 40, 60, 80, 100, 120, 140, 160, 180, 200])
    ys = np.array([0, 10, 15, 10, 0, -10, -15, -10, 0, 10, 15])
    
    curv_avg = total_absolute_curvature(xs, ys)
    curv_peak = peak_curvature_density(xs, ys, window_pts=20)
    fd = fractal_dim(xs, ys)
    
    print(f"   Road length: ~{np.sqrt(200**2 + 15**2):.0f}m")
    print(f"   Average Curvature Density: {curv_avg:.6f} rad/m")
    print(f"   Peak Curvature Density: {curv_peak:.6f} rad/m")
    print(f"   Fractal Dimension: {fd:.3f}")
    print(f"   Analysis: Both should be MODERATE and similar")
    
    # Test 3: Mostly straight with one sharp turn
    print("\n3. Road: Mostly straight with one sharp turn:")
    xs = np.array([0, 100, 100, 200])
    ys = np.array([0, 0, 100, 100])
    
    curv_avg = total_absolute_curvature(xs, ys)
    curv_peak = peak_curvature_density(xs, ys, window_pts=20)
    fd = fractal_dim(xs, ys)
    
    print(f"   Road length: ~{np.sqrt(200**2 + 100**2):.0f}m")
    print(f"   Average Curvature Density: {curv_avg:.6f} rad/m")
    print(f"   Peak Curvature Density: {curv_peak:.6f} rad/m")
    print(f"   Fractal Dimension: {fd:.3f}")
    print(f"   Analysis: Both should be LOW")
    
    print("\n" + "=" * 70)
    print("Expected Results:")
    print("- Mixed roads should have HIGH peak but MODERATE average")
    print("- Uniformly curvy roads should have similar peak and average")
    print("- Mostly straight roads should have LOW values for both")
    print("- Peak curvature should identify the 'insane curves' segments!")

if __name__ == "__main__":
    test_mixed_road_characteristics() 