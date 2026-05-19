import React, { useEffect, useRef, useState, useCallback } from 'react';
import { MapContainer, TileLayer, Polyline, useMap } from 'react-leaflet';
import { motion } from 'framer-motion';
import { MapPin, Navigation } from 'lucide-react';
import RoadDetailsPopover from './ui/road-details-popover';

// Component to handle map view updates
function MapUpdater({ center, zoom, onMapMove }) {
  const map = useMap();
  
  useEffect(() => {
    if (center && center.length === 2) {
      map.setView(center, zoom);
    }
  }, [center, zoom, map]);

  // Add event listeners for map movement with debouncing
  useEffect(() => {
    let timeoutId;
    
    const handleMapMove = () => {
      clearTimeout(timeoutId);
      timeoutId = setTimeout(() => {
        if (onMapMove) {
          onMapMove();
        }
      }, 50); // 50ms debounce
    };

    map.on('move', handleMapMove);
    map.on('zoom', handleMapMove);
    map.on('resize', handleMapMove);

    return () => {
      clearTimeout(timeoutId);
      map.off('move', handleMapMove);
      map.off('zoom', handleMapMove);
      map.off('resize', handleMapMove);
    };
  }, [map, onMapMove]);
  
  return null;
}

const RoadMap = ({ 
  selectedRoad, 
  roadDetails, 
  onRoadClick,
  allRoads = [],
  isPreviewMode = false,
  onRoadSelect,
  tripRoute = null
}) => {
  const mapRef = useRef();
  const [popoverPosition, setPopoverPosition] = useState({ x: 0, y: 0 });
  const [showPopover, setShowPopover] = useState(false);
  const [previewRoadDetails, setPreviewRoadDetails] = useState(null);
  const [lastClickPosition, setLastClickPosition] = useState(null);

  const defaultCenter = [39.7392, -104.9903]; // Denver, CO
  const defaultZoom = 10;

  const getMapCenter = () => {
    // Priority 1: Trip route center (highest priority)
    if (tripRoute?.coordinates && tripRoute.coordinates.length > 0) {
      const avgLat = tripRoute.coordinates.reduce((sum, coord) => sum + coord[1], 0) / tripRoute.coordinates.length;
      const avgLon = tripRoute.coordinates.reduce((sum, coord) => sum + coord[0], 0) / tripRoute.coordinates.length;
      return [avgLat, avgLon];
    }
    
    // Priority 2: Selected road details center
    if (roadDetails?.geometry?.center) {
      return roadDetails.geometry.center;
    }
    
    // Priority 3: Preview road details center
    if (previewRoadDetails?.geometry?.center) {
      return previewRoadDetails.geometry.center;
    }
    
    // Priority 4: If in preview mode and we have roads, calculate center from all roads
    if (isPreviewMode && allRoads.length > 0) {
      const allCoords = allRoads.flatMap(road => 
        road.geometry?.coordinates || []
      );
      if (allCoords.length > 0) {
        const avgLat = allCoords.reduce((sum, coord) => sum + coord[1], 0) / allCoords.length;
        const avgLon = allCoords.reduce((sum, coord) => sum + coord[0], 0) / allCoords.length;
        return [avgLat, avgLon];
      }
    }
    
    return defaultCenter;
  };

  const getMapZoom = () => {
    // For trip routes, use a wider zoom to show the full route
    if (tripRoute?.coordinates && tripRoute.coordinates.length > 0) {
      return 9; // Wider zoom for trip routes
    }
    
    // For trip routes (which have coordinates but no heatmap), use a wider zoom
    if (roadDetails?.geometry?.coordinates && !roadDetails?.heatmap) {
      return 10; // Wider zoom for trip routes
    }
    
    if (roadDetails?.geometry?.center || previewRoadDetails?.geometry?.center) {
      return 12;
    }
    
    // If in preview mode, use a wider zoom to show all roads
    if (isPreviewMode && allRoads.length > 0) {
      return 10;
    }
    
    return defaultZoom;
  };

  // Function to reposition popover when map moves
  const handleMapMove = useCallback(() => {
    if (showPopover && lastClickPosition && mapRef.current) {
      const map = mapRef.current;
      try {
        const containerPoint = map.latLngToContainerPoint(lastClickPosition);
        const rect = map.getContainer().getBoundingClientRect();
        
        // Calculate new position relative to the map container
        const newX = rect.left + containerPoint.x;
        const newY = rect.top + containerPoint.y;
        
        setPopoverPosition({ x: newX, y: newY });
      } catch (error) {
        console.warn('Error repositioning popover:', error);
        // If repositioning fails, close the popover
        setShowPopover(false);
      }
    }
  }, [showPopover, lastClickPosition]);

  const handleMapClick = (e) => {
    if (roadDetails || previewRoadDetails) {
      const newPosition = { x: e.originalEvent.clientX, y: e.originalEvent.clientY };
      setPopoverPosition(newPosition);
      setLastClickPosition(e.latlng);
      setShowPopover(true);
    }
  };

  const handlePolylineClick = (e) => {
    e.originalEvent.stopPropagation();
    if (roadDetails || previewRoadDetails) {
      const newPosition = { x: e.originalEvent.clientX, y: e.originalEvent.clientY };
      setPopoverPosition(newPosition);
      setLastClickPosition(e.latlng);
      setShowPopover(true);
    }
  };

  const handlePreviewRoadClick = async (road, e) => {
    e.originalEvent.stopPropagation();
    
    // Load road details for preview
    try {
      const response = await fetch('/api/road-details', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ road_name: road.road_name }),
      });
      
      if (response.ok) {
        const details = await response.json();
        setPreviewRoadDetails(details);
        
        // Update position and click location for the new road
        const newPosition = { x: e.originalEvent.clientX, y: e.originalEvent.clientY };
        setPopoverPosition(newPosition);
        setLastClickPosition(e.latlng);
        setShowPopover(true);
        
        // Call the parent handler if provided
        if (onRoadSelect) {
          onRoadSelect(road);
        }
      }
    } catch (err) {
      console.error('Failed to load road details:', err);
    }
  };

  // Reset popover state when road details change
  useEffect(() => {
    if (roadDetails) {
      // Close popover when road details change to prevent stale positioning
      setShowPopover(false);
      setLastClickPosition(null);
    }
  }, [roadDetails]);

  // Reset popover state when preview road details change
  useEffect(() => {
    if (previewRoadDetails) {
      // Close popover when preview road details change to prevent stale positioning
      setShowPopover(false);
      setLastClickPosition(null);
    }
  }, [previewRoadDetails]);

  // Debug logging
  React.useEffect(() => {
    if (isPreviewMode && allRoads.length > 0) {
      console.log('Preview mode active with roads:', allRoads.length);
      console.log('Sample road:', allRoads[0]);
    }
  }, [isPreviewMode, allRoads]);

  // Debug heatmap data
  React.useEffect(() => {
    console.log('RoadMap: roadDetails changed:', roadDetails);
    if (roadDetails) {
      console.log('Road details received:', roadDetails);
      console.log('Heatmap data:', roadDetails.heatmap);
      console.log('Heatmap segments count:', roadDetails.heatmap?.length || 0);
      if (roadDetails.heatmap && roadDetails.heatmap.length > 0) {
        console.log('First heatmap segment:', roadDetails.heatmap[0]);
        console.log('First segment coordinates:', roadDetails.heatmap[0].coordinates);
        console.log('First segment color:', roadDetails.heatmap[0].color);
        
        // Analyze color distribution
        const colors = roadDetails.heatmap.map(seg => seg.color);
        const uniqueColors = [...new Set(colors)];
        console.log('Total segments:', roadDetails.heatmap.length);
        console.log('Unique colors:', uniqueColors.length);
        console.log('Color distribution:', uniqueColors);
        
        // Check for color clustering
        const colorCounts = {};
        colors.forEach(color => {
          colorCounts[color] = (colorCounts[color] || 0) + 1;
        });
        console.log('Color counts:', colorCounts);
        
        // Check FD values
        const fds = roadDetails.heatmap.map(seg => seg.fd);
        console.log('FD range:', Math.min(...fds), 'to', Math.max(...fds));
        console.log('Sample FD values:', fds.slice(0, 10));
        
        // Check normalized curvature scores if available
        if (roadDetails.heatmap[0].curvature_score !== undefined) {
          const scores = roadDetails.heatmap.map(seg => seg.curvature_score);
          console.log('Curvature score range:', Math.min(...scores), 'to', Math.max(...scores));
          console.log('Sample curvature scores:', scores.slice(0, 10));
        }
        
        // Check curvature if available
        if (roadDetails.heatmap[0].curvature !== undefined) {
          const curvatures = roadDetails.heatmap.map(seg => seg.curvature);
          console.log('Curvature range:', Math.min(...curvatures), 'to', Math.max(...curvatures));
          console.log('Sample curvature values:', curvatures.slice(0, 10));
        }
      }
    }
  }, [roadDetails]);

  return (
    <div className="h-full w-full relative">
      {(!selectedRoad && !roadDetails && !(isPreviewMode && allRoads.length > 0)) ? (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="flex items-center justify-center h-full bg-gradient-to-br from-blue-50 to-indigo-100"
        >
          <div className="text-center max-w-md mx-auto px-6">
            <motion.div
              initial={{ scale: 0 }}
              animate={{ scale: 1 }}
              transition={{ delay: 0.2 }}
              className="text-8xl mb-6"
            >
              🗺️
            </motion.div>
            <motion.h3
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.3 }}
              className="text-2xl font-bold text-gray-900 mb-3"
            >
              {isPreviewMode && allRoads.length > 0 ? 'Preview Mode Active' : 'Ready to Explore'}
            </motion.h3>
            <motion.p
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.4 }}
              className="text-gray-600 mb-6"
            >
              {isPreviewMode && allRoads.length > 0 
                ? `${allRoads.length} roads loaded. Click on roads to see details.`
                : 'Use the discover panel to load roads and find the twistiest routes in your area.'
              }
            </motion.p>
            <motion.div
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.5 }}
              className="flex items-center justify-center gap-2 text-sm text-gray-500"
            >
              <MapPin className="h-4 w-4" />
              <span>{isPreviewMode && allRoads.length > 0 ? 'Roads should be visible on map' : 'Click the filter button to get started'}</span>
            </motion.div>
          </div>
        </motion.div>
      ) : (
        <MapContainer
          ref={mapRef}
          center={getMapCenter()}
          zoom={getMapZoom()}
          style={{ height: '100%', width: '100%' }}
          className="z-10"
          onClick={handleMapClick}
          key={`${isPreviewMode}-${allRoads.length}`}
        >
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          
          <MapUpdater center={getMapCenter()} zoom={getMapZoom()} onMapMove={handleMapMove} />
          
          {/* Trip Route: Always show the main route when available */}
          {tripRoute?.coordinates && (
            <Polyline
              positions={tripRoute.coordinates.map(coord => [coord[1], coord[0]])}
              color="#10b981"
              weight={8}
              opacity={0.9}
              eventHandlers={{
                click: handlePolylineClick
              }}
            />
          )}
          
          {/* Preview Mode: Show all roads in light grey */}
          {isPreviewMode && allRoads.map((road, index) => (
            road.geometry && road.geometry.coordinates && (
              <Polyline
                key={`preview-${index}`}
                positions={road.geometry.coordinates.map(coord => [coord[1], coord[0]])}
                color="#6b7280"
                weight={4}
                opacity={0.8}
                eventHandlers={{
                  click: (e) => handlePreviewRoadClick(road, e)
                }}
              />
            )
          ))}
          
          {/* Discovery Mode: Heatmap segments */}
          {!isPreviewMode && roadDetails?.heatmap?.map((segment, index) => (
            <Polyline
              key={index}
              positions={segment.coordinates}
              color={segment.color}
              weight={8}
              opacity={0.9}
              eventHandlers={{
                click: handlePolylineClick
              }}
            />
          ))}

          {/* Discovery Mode: Main road path (only if no heatmap) */}
          {!isPreviewMode && roadDetails?.geometry?.coordinates && (!roadDetails.heatmap || roadDetails.heatmap.length === 0) && (
            <Polyline
              positions={roadDetails.geometry.coordinates.map(coord => [coord[1], coord[0]])}
              color="#3b82f6"
              weight={6}
              opacity={0.8}
              eventHandlers={{
                click: handlePolylineClick
              }}
            />
          )}
        </MapContainer>
      )}

      {/* Map attribution overlay */}
      <div className="absolute bottom-2 left-2 z-20 bg-white/90 backdrop-blur-sm px-2 py-1 rounded text-xs text-gray-600">
        © OpenStreetMap contributors
      </div>

      {/* Road Details Popover */}
      <RoadDetailsPopover
        details={isPreviewMode ? previewRoadDetails : roadDetails}
        isOpen={showPopover}
        onClose={() => setShowPopover(false)}
        position={popoverPosition}
        isPreviewMode={isPreviewMode}
      />
    </div>
  );
};

export default RoadMap; 
