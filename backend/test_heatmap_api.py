#!/usr/bin/env python3
"""
Test script to validate the improved heatmap generation through the API
"""

import requests
import json
import os
import time

def test_heatmap_generation():
    """Test the improved heatmap generation through the API"""
    if os.environ.get("SERPE_RUN_LIVE_API_TESTS") != "1":
        try:
            import pytest
            pytest.skip("requires a running Flask API; set SERPE_RUN_LIVE_API_TESTS=1")
        except ImportError:
            print("Skipping live API test; set SERPE_RUN_LIVE_API_TESTS=1 to run it")
            return
    
    base_url = "http://localhost:5050"
    
    print("=== Testing Improved Heatmap Generation ===")
    
    # First, load a road network
    print("Loading road network...")
    load_response = requests.post(f"{base_url}/api/load-roads", json={
        "place": "Golden, CO, USA",
        "dist_m": 5000
    })
    
    if load_response.status_code != 200:
        print(f"Failed to load roads: {load_response.text}")
        return
    
    print("Road network loaded successfully")
    
    # Get available road names
    print("Getting available roads...")
    roads_response = requests.get(f"{base_url}/api/road-names")
    
    if roads_response.status_code != 200:
        print(f"Failed to get road names: {roads_response.text}")
        return
    
    road_names = roads_response.json()
    print(f"Found {len(road_names)} roads")
    
    if not road_names:
        print("No roads available for testing")
        return
    
    # Test the first few roads
    test_roads = road_names[:3]
    
    for road_name in test_roads:
        print(f"\n--- Testing road: {road_name} ---")
        
        # Get road details
        details_response = requests.post(f"{base_url}/api/road-details", json={
            "road_name": road_name
        })
        
        if details_response.status_code != 200:
            print(f"Failed to get details for {road_name}: {details_response.text}")
            continue
        
        details = details_response.json()
        
        if 'heatmap' not in details or not details['heatmap']:
            print(f"No heatmap data for {road_name}")
            continue
        
        heatmap = details['heatmap']
        print(f"Generated {len(heatmap)} heatmap segments")
        
        # Analyze color distribution
        colors = [seg['color'] for seg in heatmap]
        unique_colors = set(colors)
        print(f"Unique colors: {len(unique_colors)}")
        
        # Check FD values
        fds = [seg['fd'] for seg in heatmap]
        fd_range = max(fds) - min(fds)
        print(f"FD range: {min(fds):.3f} to {max(fds):.3f} (variation: {fd_range:.3f})")
        
        # Check complexity scores if available
        if 'complexity_score' in heatmap[0]:
            scores = [seg['complexity_score'] for seg in heatmap]
            score_range = max(scores) - min(scores)
            print(f"Complexity score range: {min(scores):.3f} to {max(scores):.3f} (variation: {score_range:.3f})")
            
            # Check if we have good color variation
            if score_range > 0.1:
                print("✅ Good color variation - colors should be distinct")
            elif score_range > 0.05:
                print("⚠️  Moderate color variation - some colors may appear similar")
            else:
                print("❌ Low color variation - colors will appear similar/solid")
        else:
            # Old format - check FD variation
            if fd_range > 0.1:
                print("✅ Good FD variation - colors should be distinct")
            elif fd_range > 0.05:
                print("⚠️  Moderate FD variation - some colors may appear similar")
            else:
                print("❌ Low FD variation - colors will appear similar/solid")
        
        # Show sample colors
        print("Sample colors:")
        for i in range(0, min(5, len(colors))):
            print(f"  Segment {i}: {colors[i]}")
        
        # Wait a bit between requests
        time.sleep(1)

if __name__ == "__main__":
    test_heatmap_generation()
