import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { MapPin, Settings, X, List, Route } from 'lucide-react';
import DiscoverMode from './components/DiscoverMode';
import RoadDetails from './components/RoadDetails';
import RoadMap from './components/RoadMap';
import TripPlanner from './components/TripPlanner';
import SidePanel from './components/ui/side-panel';
import BottomSheet from './components/ui/bottom-sheet';
import FloatingActions from './components/ui/floating-actions';
import RoadListPanel from './components/ui/road-list-panel';
import { Button } from './components/ui/button';
import { getStatus, getRoadDetails } from './services/api';

function App() {
  const [selectedRoad, setSelectedRoad] = useState(null);
  const [roadDetails, setRoadDetails] = useState(null);
  const [discoveredRoads, setDiscoveredRoads] = useState([]);
  const [allRoads, setAllRoads] = useState([]); // All available roads for preview
  const [currentRoadIndex, setCurrentRoadIndex] = useState(0);
  const [error, setError] = useState(null);
  const [status, setStatus] = useState(null);
  const [isSidePanelOpen, setIsSidePanelOpen] = useState(false);
  const [isBottomSheetOpen, setIsBottomSheetOpen] = useState(false);
  const [isRoadListOpen, setIsRoadListOpen] = useState(false);
  const [isTripPlannerOpen, setIsTripPlannerOpen] = useState(false);
  const [showMap, setShowMap] = useState(true);
  const [isPreviewMode, setIsPreviewMode] = useState(true); // Start in preview mode
  const [tripData, setTripData] = useState(null);

  React.useEffect(() => {
    checkStatus();
  }, []);

  const checkStatus = async () => {
    try {
      const apiStatus = await getStatus();
      setStatus(apiStatus);
    } catch (err) {
      // Optionally handle error
    }
  };

  const handleRoadSelect = async (road, index = 0, keepPanelOpen = false) => {
    setSelectedRoad(road);
    setCurrentRoadIndex(index);
    
    // Only close the panel if keepPanelOpen is false
    if (!keepPanelOpen) {
      setIsRoadListOpen(false);
    }
    
    // If the road already has coordinates (from trip planning), use it directly
    if (road.coordinates && road.geometry) {
      console.log('Using existing road data:', road);
      setRoadDetails(road);
    } else {
      // Load road details when a road is selected
      try {
        const details = await getRoadDetails(road.road_name);
        console.log('Loaded road details from API:', details);
        setRoadDetails(details);
      } catch (err) {
        console.error('Failed to load road details:', err);
      }
    }
  };

  const handleRoadDetails = (details) => {
    setRoadDetails(details);
    // Don't open bottom sheet anymore - use popover instead
  };

  const handleDiscoveredRoads = async (roads) => {
    setDiscoveredRoads(roads);
    setIsPreviewMode(false); // Switch to discovery mode
    if (roads.length > 0) {
      // Select the first road and load its details
      const firstRoad = roads[0];
      setSelectedRoad(firstRoad);
      setCurrentRoadIndex(0);
      setIsRoadListOpen(true); // Automatically open the road list panel
      
      try {
        const details = await getRoadDetails(firstRoad.road_name);
        setRoadDetails(details);
      } catch (err) {
        console.error('Failed to load road details:', err);
      }
    }
  };

  const handleAllRoadsLoaded = (roads) => {
    setAllRoads(roads);
    setIsPreviewMode(true);
    setSelectedRoad(null);
    setRoadDetails(null);
    setDiscoveredRoads([]);
  };

  const handleFilter = () => {
    setIsSidePanelOpen(true);
  };

  const handleTripPlanner = () => {
    setIsTripPlannerOpen(true);
  };

  const handleTripPlanned = (tripResult) => {
    console.log('App received trip result:', tripResult);
    setTripData(tripResult);
    setIsTripPlannerOpen(false);
    
    // Set the trip route as the selected road for map display
    const coordinates = tripResult.route.coordinates;
    const avgLat = coordinates.reduce((sum, coord) => sum + coord[1], 0) / coordinates.length;
    const avgLon = coordinates.reduce((sum, coord) => sum + coord[0], 0) / coordinates.length;
    
    const tripRoute = {
      road_name: `Trip: ${tripResult.route.instructions[0]} to ${tripResult.route.instructions[2]}`,
      length_mi: tripResult.route.distance_mi,
      coordinates: tripResult.route.coordinates,
      geometry: {
        coordinates: tripResult.route.coordinates,
        center: [avgLat, avgLon]
      }
    };
    // Don't set trip route as roadDetails - keep it separate for tripRoute prop
    setSelectedRoad(null);
    setRoadDetails(null);
    
    // Convert trip fun roads to discovered roads format for map display
    const tripRoads = tripResult.fun_roads.map(road => ({
      road_name: road.road_name,
      length_mi: road.length_mi,
      fd_overall: road.fd_overall,
      fd_peak: road.fd_peak,
      total_curvature: road.total_curvature,
      peak_curvature_density: road.peak_curvature_density,
      coordinates: road.coordinates,
      geometry: {
        coordinates: road.coordinates
      }
    }));
    setDiscoveredRoads(tripRoads);
    setIsPreviewMode(false);
    
    // Automatically open the road list panel after trip planning
    if (tripRoads.length > 0) {
      setIsRoadListOpen(true);
      setCurrentRoadIndex(0);
    }
  };

  const handleResetView = () => {
    setSelectedRoad(null);
    setRoadDetails(null);
    setDiscoveredRoads([]);
    setCurrentRoadIndex(0);
    // If we have all roads loaded, go back to preview mode
    if (allRoads.length > 0) {
      setIsPreviewMode(true);
    }
  };

  const handleToggleList = () => {
    if (discoveredRoads.length > 0) {
      setIsRoadListOpen(true);
    } else {
      setShowMap(false);
      setIsSidePanelOpen(true);
    }
  };

  const handleToggleMap = () => {
    setShowMap(true);
    setIsSidePanelOpen(false);
    setIsRoadListOpen(false);
  };

  const handlePreviousRoad = async () => {
    if (currentRoadIndex > 0) {
      const newIndex = currentRoadIndex - 1;
      const road = discoveredRoads[newIndex];
      setCurrentRoadIndex(newIndex);
      setSelectedRoad(road);
      
      try {
        const details = await getRoadDetails(road.road_name);
        setRoadDetails(details);
      } catch (err) {
        console.error('Failed to load road details:', err);
      }
    }
  };

  const handleNextRoad = async () => {
    if (currentRoadIndex < discoveredRoads.length - 1) {
      const newIndex = currentRoadIndex + 1;
      const road = discoveredRoads[newIndex];
      setCurrentRoadIndex(newIndex);
      setSelectedRoad(road);
      
      try {
        const details = await getRoadDetails(road.road_name);
        setRoadDetails(details);
      } catch (err) {
        console.error('Failed to load road details:', err);
      }
    }
  };



  return (
    <div className="h-screen bg-gray-50">
      {/* Header */}
      <motion.header 
        initial={{ y: -100 }}
        animate={{ y: 0 }}
        className="bg-white shadow-sm border-b z-30 relative"
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between h-16">
            <div className="flex items-center">
              <h1 className="text-2xl font-bold text-gray-900">🌀 Serpe</h1>
              <span className="ml-2 text-sm text-gray-500">Road Complexity Explorer</span>
            </div>
            
            <div className="flex items-center gap-2">
              {/* Mode indicator */}
              {allRoads.length > 0 && (
                <div className="flex items-center gap-2 text-sm">
                  {isPreviewMode ? (
                    <div className="text-blue-600">
                      <span className="font-medium">Preview Mode</span>
                      <span className="ml-1">({allRoads.length} roads)</span>
                    </div>
                  ) : (
                    <div className="text-green-600">
                      <span className="font-medium">Discovery Mode</span>
                      <span className="ml-1">({discoveredRoads.length} ranked)</span>
                    </div>
                  )}
                </div>
              )}
              
              {discoveredRoads.length > 0 && (
                <div className="flex items-center gap-2 text-sm text-green-600">
                  <List className="h-4 w-4" />
                  <span>{discoveredRoads.length} roads found</span>
                </div>
              )}
              
              {status && !status.loaded && discoveredRoads.length === 0 && allRoads.length === 0 && (
                <div className="flex items-center gap-2 text-sm text-orange-600">
                  <MapPin className="h-4 w-4" />
                  <span>No roads loaded</span>
                </div>
              )}
              
              {/* Mode toggle button */}
              {allRoads.length > 0 && discoveredRoads.length > 0 && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setIsPreviewMode(!isPreviewMode)}
                  className="hidden md:flex"
                >
                  {isPreviewMode ? (
                    <>
                      <List className="h-4 w-4 mr-2" />
                      Show Ranked
                    </>
                  ) : (
                    <>
                      <MapPin className="h-4 w-4 mr-2" />
                      Show All
                    </>
                  )}
                </Button>
              )}
              
              <Button
                variant="outline"
                size="sm"
                onClick={() => setIsTripPlannerOpen(true)}
                className="hidden md:flex"
              >
                <Route className="h-4 w-4 mr-2" />
                Trip Planner
              </Button>
              
              <Button
                variant="outline"
                size="sm"
                onClick={() => setIsSidePanelOpen(true)}
                className="hidden md:flex"
              >
                <Settings className="h-4 w-4 mr-2" />
                Discover
              </Button>
            </div>
          </div>
        </div>
      </motion.header>

      {/* Main Content */}
      <div className="h-[calc(100vh-4rem)] relative">
        {/* Map View */}
        <AnimatePresence mode="wait">
          {showMap ? (
            <motion.div
              key="map"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="h-full w-full"
            >
              <RoadMap 
                selectedRoad={selectedRoad}
                roadDetails={roadDetails}
                allRoads={allRoads}
                isPreviewMode={isPreviewMode}
                onRoadSelect={handleRoadSelect}
                tripRoute={tripData?.route}
              />
            </motion.div>
          ) : (
            <motion.div
              key="list"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="h-full w-full bg-white"
            >
              <div className="h-full flex items-center justify-center">
                <div className="text-center">
                  <div className="text-6xl mb-4">🗺️</div>
                  <h3 className="text-xl font-semibold text-gray-900 mb-2">Map View</h3>
                  <p className="text-gray-600">Switch back to map view to explore roads</p>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Floating Action Buttons */}
        <FloatingActions
          onFilter={handleFilter}
          onResetView={handleResetView}
          onToggleList={handleToggleList}
          onToggleMap={handleToggleMap}
          onTripPlanner={() => setIsTripPlannerOpen(true)}
          showList={!showMap}
          showMap={showMap}
        />

        {/* Error Toast */}
        <AnimatePresence>
          {error && (
            <motion.div
              initial={{ opacity: 0, y: 50 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 50 }}
              className="fixed top-20 left-1/2 transform -translate-x-1/2 z-50"
            >
              <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-lg shadow-lg flex items-center gap-2">
                <span>{error}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setError(null)}
                  className="h-6 w-6 p-0"
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Side Panel for Discovery */}
      <SidePanel
        isOpen={isSidePanelOpen}
        onClose={() => setIsSidePanelOpen(false)}
        title="Discover Roads"
      >
        <div className="p-4">
          <DiscoverMode 
            onRoadSelect={handleRoadSelect}
            onRoadDetails={handleRoadDetails}
            onDiscoveredRoads={handleDiscoveredRoads}
            onDiscoveryComplete={() => setIsSidePanelOpen(false)}
            onAllRoadsLoaded={handleAllRoadsLoaded}
            isPreviewMode={isPreviewMode}
            allRoadsCount={allRoads.length}
            currentPlace={status?.last_place || ''}
          />
        </div>
      </SidePanel>

      {/* Side Panel for Trip Planner */}
      <SidePanel
        isOpen={isTripPlannerOpen}
        onClose={() => setIsTripPlannerOpen(false)}
        title="Trip Planner"
      >
        <TripPlanner 
          onTripPlanned={handleTripPlanned}
          onClose={() => setIsTripPlannerOpen(false)}
        />
      </SidePanel>

      {/* Road List Panel */}
      <RoadListPanel
        roads={discoveredRoads}
        currentIndex={currentRoadIndex}
        onRoadSelect={handleRoadSelect}
        onClose={() => setIsRoadListOpen(false)}
        isOpen={isRoadListOpen}
        onPrevious={handlePreviousRoad}
        onNext={handleNextRoad}
      />

      {/* Bottom Sheet for Road Details (fallback) */}
      <BottomSheet
        isOpen={isBottomSheetOpen}
        onClose={() => setIsBottomSheetOpen(false)}
        title={roadDetails?.road_name || "Road Details"}
      >
        {roadDetails && <RoadDetails details={roadDetails} />}
      </BottomSheet>
    </div>
  );
}

export default App; 