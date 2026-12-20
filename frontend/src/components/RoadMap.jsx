import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { MapContainer, Polyline, TileLayer, useMap } from 'react-leaflet';
import { motion } from 'framer-motion';
import { MapPin } from 'lucide-react';
import RoadDetailsPopover from './ui/road-details-popover';

function MapUpdater({ center, zoom, onMapMove }) {
  const map = useMap();

  useEffect(() => {
    if (center && center.length === 2) {
      map.setView(center, zoom);
    }
  }, [center, zoom, map]);

  useEffect(() => {
    let timeoutId;

    const handleMapMove = () => {
      clearTimeout(timeoutId);
      timeoutId = setTimeout(() => {
        if (onMapMove) {
          onMapMove();
        }
      }, 50);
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
  roads = [],
  onRoadSelect
}) => {
  const mapRef = useRef();
  const [popoverPosition, setPopoverPosition] = useState({ x: 0, y: 0 });
  const [showPopover, setShowPopover] = useState(false);
  const [lastClickPosition, setLastClickPosition] = useState(null);

  const defaultCenter = [39.7392, -104.9903];
  const defaultZoom = 10;

  const selectedRoadKey = selectedRoad?.id || selectedRoad?.road_name;

  const mapCenter = useMemo(() => {
    if (roadDetails?.geometry?.center) {
      return roadDetails.geometry.center;
    }

    const allCoords = roads.flatMap(road => road.geometry?.coordinates || []);
    if (allCoords.length > 0) {
      const avgLat = allCoords.reduce((sum, coord) => sum + coord[1], 0) / allCoords.length;
      const avgLon = allCoords.reduce((sum, coord) => sum + coord[0], 0) / allCoords.length;
      return [avgLat, avgLon];
    }

    return defaultCenter;
  }, [roadDetails, roads]);

  const mapZoom = roadDetails?.geometry?.center ? 12 : defaultZoom;

  const getRoadWeight = (road) => {
    const roadKey = road.id || road.road_name;
    if (roadKey === selectedRoadKey) {
      return 6;
    }
    return 4;
  };

  const getRoadOpacity = (road) => {
    const roadKey = road.id || road.road_name;
    if (!selectedRoadKey || roadKey === selectedRoadKey) {
      return 0.9;
    }
    return 0.45;
  };

  const handleMapMove = useCallback(() => {
    if (showPopover && lastClickPosition && mapRef.current) {
      const map = mapRef.current;
      try {
        const containerPoint = map.latLngToContainerPoint(lastClickPosition);
        const rect = map.getContainer().getBoundingClientRect();
        setPopoverPosition({
          x: rect.left + containerPoint.x,
          y: rect.top + containerPoint.y
        });
      } catch (error) {
        setShowPopover(false);
      }
    }
  }, [showPopover, lastClickPosition]);

  const handleRoadClick = async (road, index, e) => {
    e.originalEvent.stopPropagation();
    setPopoverPosition({ x: e.originalEvent.clientX, y: e.originalEvent.clientY });
    setLastClickPosition(e.latlng);
    setShowPopover(true);

    if (onRoadSelect) {
      await onRoadSelect(road, index, true);
    }
  };

  return (
    <div className="h-full w-full relative">
      {roads.length === 0 ? (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="flex items-center justify-center h-full bg-linear-to-br/srgb from-blue-50 to-indigo-100"
        >
          <div className="text-center max-w-md mx-auto px-6">
            <motion.div
              initial={{ scale: 0 }}
              animate={{ scale: 1 }}
              transition={{ delay: 0.2 }}
              className="mb-6 flex justify-center"
            >
              <MapPin className="h-20 w-20 text-blue-500" />
            </motion.div>
            <motion.h3
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.3 }}
              className="text-2xl font-bold text-gray-900 mb-3"
            >
              Ready to Explore
            </motion.h3>
            <motion.p
              initial={{ opacity: 0, y: 20 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.4 }}
              className="text-gray-600 mb-6"
            >
              Load a location to browse pre-ranked roads from PostGIS.
            </motion.p>
          </div>
        </motion.div>
      ) : (
        <MapContainer
          ref={mapRef}
          center={mapCenter}
          zoom={mapZoom}
          style={{ height: '100%', width: '100%' }}
          className="z-10"
        >
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />

          <MapUpdater center={mapCenter} zoom={mapZoom} onMapMove={handleMapMove} />

          {roads.map((road, index) => (
            road.geometry?.coordinates && (
              <Polyline
                key={road.id || `${road.road_name}-${index}`}
                positions={road.geometry.coordinates.map(coord => [coord[1], coord[0]])}
                color="#2563eb"
                weight={getRoadWeight(road)}
                opacity={getRoadOpacity(road)}
                eventHandlers={{
                  click: (e) => handleRoadClick(road, index, e)
                }}
              />
            )
          ))}

          {roadDetails?.heatmap?.map((segment, index) => (
            <Polyline
              key={`heatmap-${index}`}
              positions={segment.coordinates}
              color={segment.color}
              weight={8}
              opacity={0.95}
              eventHandlers={{
                click: (e) => {
                  e.originalEvent.stopPropagation();
                  setPopoverPosition({ x: e.originalEvent.clientX, y: e.originalEvent.clientY });
                  setLastClickPosition(e.latlng);
                  setShowPopover(true);
                }
              }}
            />
          ))}

          {roadDetails?.geometry?.coordinates && (!roadDetails.heatmap || roadDetails.heatmap.length === 0) && (
            <Polyline
              positions={roadDetails.geometry.coordinates.map(coord => [coord[1], coord[0]])}
              color="#1d4ed8"
              weight={8}
              opacity={0.95}
              eventHandlers={{
                click: (e) => {
                  e.originalEvent.stopPropagation();
                  setPopoverPosition({ x: e.originalEvent.clientX, y: e.originalEvent.clientY });
                  setLastClickPosition(e.latlng);
                  setShowPopover(true);
                }
              }}
            />
          )}
        </MapContainer>
      )}

      <div className="absolute bottom-2 left-2 z-20 bg-[rgb(255_255_255/0.9)] backdrop-blur-sm px-2 py-1 rounded text-xs text-gray-600">
        © OpenStreetMap contributors
      </div>

      <RoadDetailsPopover
        details={roadDetails || selectedRoad}
        isOpen={showPopover}
        onClose={() => setShowPopover(false)}
        position={popoverPosition}
      />
    </div>
  );
};

export default RoadMap;
