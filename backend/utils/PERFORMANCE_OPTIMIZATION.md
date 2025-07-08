# OSMnx Performance Optimization Guide

This guide outlines strategies to streamline OSMnx road fetching for congested areas while maintaining responsiveness and road discovery quality.

## Key Performance Bottlenecks

1. **Graph Download**: OSM data downloads can be slow for large areas
2. **Graph Processing**: Complex road networks require significant computation
3. **Fractal Dimension Calculation**: Most computationally expensive operation
4. **Path Finding**: Finding optimal road paths can be slow for complex networks

## Optimization Strategies

### 1. Caching and Persistence

**Problem**: Repeated downloads of the same area data
**Solution**: Cache downloaded graphs to avoid re-downloading

```python
import pickle
import hashlib
import os

def get_cache_path(place: str) -> str:
    """Generate cache file path for a place"""
    place_hash = hashlib.md5(place.encode()).hexdigest()
    return f"cache/{place_hash}.pkl"

def load_graph_with_cache(place: str, dist_m: float = 40000):
    """Load graph with caching to avoid repeated downloads"""
    cache_path = get_cache_path(place)
    
    # Try to load from cache first
    if os.path.exists(cache_path):
        try:
            with open(cache_path, 'rb') as f:
                return pickle.load(f)
        except Exception:
            pass
    
    # Load fresh data
    G = get_graph(place, dist_m)
    
    # Cache the result
    try:
        os.makedirs("cache", exist_ok=True)
        with open(cache_path, 'wb') as f:
            pickle.dump(G, f)
    except Exception:
        pass
    
    return G
```

### 2. Early Filtering

**Problem**: Processing all roads, including uninteresting ones
**Solution**: Filter roads before expensive FD calculations

```python
def discover_roads_optimized(G, edges, min_len: float, min_speed: float, 
                           peak_window: float, max_roads: int = 50):
    """Optimized discovery with early filtering"""
    
    # Pre-filter by basic criteria
    road_candidates = []
    for name in edges['name'].unique():
        road_edges = edges[edges['name'] == name]
        total_length = road_edges['length'].sum()
        length_mi = total_length * 0.000621371
        
        if length_mi < min_len:
            continue
            
        avg_speed = road_edges['speed_kph'].mean()
        if avg_speed < min_speed:
            continue
            
        road_candidates.append({
            'name': name,
            'length_mi': length_mi,
            'avg_speed': avg_speed
        })
    
    # Sort and limit candidates
    road_candidates.sort(key=lambda x: x['length_mi'], reverse=True)
    road_candidates = road_candidates[:max_roads]
    
    # Process only top candidates with FD calculation
    results = []
    for candidate in road_candidates:
        # ... expensive FD calculation here
        pass
    
    return results
```

### 3. Custom OSM Filters

**Problem**: Downloading unnecessary road types
**Solution**: Use custom filters to focus on interesting road types

```python
def get_graph_optimized(place: str, dist_m: float = 40000):
    """Load graph with custom filter for performance"""
    
    # Focus on road types likely to be twisty
    custom_filter = '["highway"~"primary|secondary|tertiary|residential|unclassified|service"]'
    
    G = ox.graph_from_address(
        place, 
        dist=dist_m, 
        network_type='drive',
        custom_filter=custom_filter,
        simplify=True,
        truncate_by_edge=True
    )
    
    return G
```

### 4. Batch Processing with Limits

**Problem**: Processing too many roads at once
**Solution**: Process roads in batches with progress tracking

```python
def process_roads_in_batches(road_candidates, batch_size=10):
    """Process roads in batches for better responsiveness"""
    
    results = []
    total_batches = (len(road_candidates) + batch_size - 1) // batch_size
    
    for i in range(0, len(road_candidates), batch_size):
        batch = road_candidates[i:i + batch_size]
        
        # Process batch
        batch_results = []
        for candidate in batch:
            # ... process individual road
            pass
        
        results.extend(batch_results)
        
        # Log progress
        batch_num = i // batch_size + 1
        print(f"Processed batch {batch_num}/{total_batches}")
    
    return results
```

### 5. Adaptive Distance and Resolution

**Problem**: Using fixed parameters for all areas
**Solution**: Adjust parameters based on area characteristics

```python
def get_adaptive_parameters(place: str):
    """Get adaptive parameters based on place characteristics"""
    
    # Urban areas: smaller distance, higher resolution
    if any(keyword in place.lower() for keyword in ['city', 'urban', 'downtown']):
        return {
            'dist_m': 20000,
            'min_length_m': 200,
            'max_roads': 30
        }
    
    # Rural areas: larger distance, lower resolution
    elif any(keyword in place.lower() for keyword in ['rural', 'country', 'mountain']):
        return {
            'dist_m': 60000,
            'min_length_m': 50,
            'max_roads': 100
        }
    
    # Default parameters
    return {
        'dist_m': 40000,
        'min_length_m': 100,
        'max_roads': 50
    }
```

### 6. Parallel Processing

**Problem**: Sequential processing of roads
**Solution**: Use parallel processing for independent operations

```python
from concurrent.futures import ThreadPoolExecutor
import multiprocessing

def process_road_parallel(road_info):
    """Process a single road (for parallel execution)"""
    # ... road processing logic
    return result

def discover_roads_parallel(road_candidates, max_workers=None):
    """Process roads in parallel"""
    
    if max_workers is None:
        max_workers = min(multiprocessing.cpu_count(), 4)
    
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(process_road_parallel, candidate) 
                  for candidate in road_candidates]
        
        results = []
        for future in as_completed(futures):
            try:
                result = future.result()
                if result:
                    results.append(result)
            except Exception as e:
                print(f"Error processing road: {e}")
    
    return results
```

### 7. Progressive Loading

**Problem**: Long wait times for complete results
**Solution**: Return results progressively as they're processed

```python
def discover_roads_progressive(G, edges, min_len: float, min_speed: float, 
                             peak_window: float, max_roads: int = 50):
    """Discover roads with progressive results"""
    
    # Initial quick results
    quick_results = get_quick_results(G, edges, min_len, min_speed)
    yield quick_results
    
    # Detailed results in background
    detailed_results = get_detailed_results(G, edges, quick_results, peak_window)
    yield detailed_results
```

## Implementation Recommendations

### For High-Volume Areas (Cities)

1. **Use caching aggressively**
2. **Limit search distance** (20-30km)
3. **Focus on specific road types** (primary, secondary, tertiary)
4. **Process in small batches** (10-20 roads at a time)
5. **Use early filtering** to eliminate 80% of roads before FD calculation

### For Rural/Mountainous Areas

1. **Larger search distances** (50-80km)
2. **Include more road types** (service, unclassified)
3. **Lower minimum length thresholds**
4. **Process more roads** (50-100 candidates)

### Configuration Examples

```python
# Urban configuration
URBAN_CONFIG = {
    'dist_m': 25000,
    'custom_filter': '["highway"~"primary|secondary|tertiary"]',
    'min_length_m': 200,
    'max_roads': 30,
    'batch_size': 5
}

# Rural configuration  
RURAL_CONFIG = {
    'dist_m': 60000,
    'custom_filter': '["highway"~"primary|secondary|tertiary|residential|service"]',
    'min_length_m': 50,
    'max_roads': 80,
    'batch_size': 15
}

# Mountain configuration
MOUNTAIN_CONFIG = {
    'dist_m': 80000,
    'custom_filter': '["highway"~"primary|secondary|tertiary|residential|service|unclassified"]',
    'min_length_m': 25,
    'max_roads': 100,
    'batch_size': 20
}
```

## Monitoring and Metrics

Track these metrics to optimize performance:

```python
import time

def measure_performance(func):
    """Decorator to measure function performance"""
    def wrapper(*args, **kwargs):
        start_time = time.time()
        result = func(*args, **kwargs)
        end_time = time.time()
        
        print(f"{func.__name__} took {end_time - start_time:.2f} seconds")
        return result
    return wrapper
```

## Expected Performance Improvements

With these optimizations, you should see:

- **50-80% reduction** in initial load times (with caching)
- **60-90% reduction** in discovery time (with early filtering)
- **Better responsiveness** for congested areas
- **Maintained quality** of road discovery results

## Next Steps

1. Implement caching in your current API
2. Add early filtering to reduce FD calculations
3. Use adaptive parameters based on area type
4. Monitor performance metrics
5. Adjust batch sizes based on your specific use case 