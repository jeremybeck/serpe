import React, { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { List, MapPin, Settings, X } from 'lucide-react';
import DiscoverMode from './components/DiscoverMode';
import RoadMap from './components/RoadMap';
import SidePanel from './components/ui/side-panel';
import FloatingActions from './components/ui/floating-actions';
import RoadListPanel from './components/ui/road-list-panel';
import { Button } from './components/ui/button';
import { getRoadDetails, getStatus } from './services/api';

function App() {
  const [roads, setRoads] = useState([]);
  const [selectedRoad, setSelectedRoad] = useState(null);
  const [roadDetails, setRoadDetails] = useState(null);
  const [currentRoadIndex, setCurrentRoadIndex] = useState(0);
  const [error, setError] = useState(null);
  const [status, setStatus] = useState(null);
  const [isSidePanelOpen, setIsSidePanelOpen] = useState(false);
  const [isRoadListOpen, setIsRoadListOpen] = useState(false);

  React.useEffect(() => {
    checkStatus();
  }, []);

  const checkStatus = async () => {
    try {
      const apiStatus = await getStatus();
      setStatus(apiStatus);
    } catch (err) {
      setError(err.message);
    }
  };

  const loadDetailsForRoad = async (road) => {
    try {
      const details = await getRoadDetails(road);
      setRoadDetails(details);
      return details;
    } catch (err) {
      setError(err.message);
      return null;
    }
  };

  const handleRoadSelect = async (road, index = 0, keepPanelOpen = true) => {
    setSelectedRoad(road);
    setCurrentRoadIndex(index);

    if (!keepPanelOpen) {
      setIsRoadListOpen(false);
    }

    await loadDetailsForRoad(road);
  };

  const handleRoadsLoaded = (result) => {
    const loadedRoads = result.roads || [];
    setRoads(loadedRoads);
    setSelectedRoad(null);
    setRoadDetails(null);
    setCurrentRoadIndex(0);
    setIsRoadListOpen(loadedRoads.length > 0);
    setStatus(prevStatus => ({
      ...(prevStatus || {}),
      loaded: true,
      last_place: result.place,
      bounds: result.bounds,
      data_source: result.source || prevStatus?.data_source
    }));
  };

  const handleResetView = () => {
    setSelectedRoad(null);
    setRoadDetails(null);
    setCurrentRoadIndex(0);
  };

  const handleToggleList = () => {
    if (roads.length > 0) {
      setIsRoadListOpen(true);
    } else {
      setIsSidePanelOpen(true);
    }
  };

  const handlePreviousRoad = async () => {
    if (currentRoadIndex > 0) {
      const newIndex = currentRoadIndex - 1;
      await handleRoadSelect(roads[newIndex], newIndex, true);
    }
  };

  const handleNextRoad = async () => {
    if (currentRoadIndex < roads.length - 1) {
      const newIndex = currentRoadIndex + 1;
      await handleRoadSelect(roads[newIndex], newIndex, true);
    }
  };

  return (
    <div className="h-screen bg-gray-50">
      <motion.header
        initial={{ y: -100 }}
        animate={{ y: 0 }}
        className="bg-white shadow-sm border-b z-30 relative"
      >
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex items-center justify-between h-16">
            <div className="flex items-center">
              <h1 className="text-2xl font-bold text-gray-900">Serpe</h1>
              <span className="ml-2 text-sm text-gray-500">Road Complexity Explorer</span>
            </div>

            <div className="flex items-center gap-2">
              {roads.length > 0 && (
                <div className="hidden sm:flex items-center gap-2 text-sm text-blue-600">
                  <List className="h-4 w-4" />
                  <span className="font-medium">{roads.length} roads loaded</span>
                </div>
              )}

              {status && !status.loaded && roads.length === 0 && (
                <div className="hidden sm:flex items-center gap-2 text-sm text-orange-600">
                  <MapPin className="h-4 w-4" />
                  <span>No roads loaded</span>
                </div>
              )}

              <Button
                variant="outline"
                size="sm"
                onClick={() => setIsRoadListOpen(true)}
                disabled={roads.length === 0}
                className="hidden md:flex"
              >
                <List className="h-4 w-4 mr-2" />
                Roads
              </Button>

              <Button
                variant="outline"
                size="sm"
                onClick={() => setIsSidePanelOpen(true)}
                className="hidden md:flex"
              >
                <Settings className="h-4 w-4 mr-2" />
                Load Roads
              </Button>
            </div>
          </div>
        </div>
      </motion.header>

      <div className="h-[calc(100vh-4rem)] relative">
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="h-full w-full"
        >
          <RoadMap
            selectedRoad={selectedRoad}
            roadDetails={roadDetails}
            roads={roads}
            onRoadSelect={handleRoadSelect}
          />
        </motion.div>

        <FloatingActions
          onFilter={() => setIsSidePanelOpen(true)}
          onResetView={handleResetView}
          onToggleList={handleToggleList}
          onToggleMap={() => setIsRoadListOpen(false)}
          showMap
        />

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

      <SidePanel
        isOpen={isSidePanelOpen}
        onClose={() => setIsSidePanelOpen(false)}
        title="Load Roads"
      >
        <div className="p-4">
          <DiscoverMode
            onRoadsLoaded={handleRoadsLoaded}
            onLoadComplete={() => setIsSidePanelOpen(false)}
            roadsCount={roads.length}
            currentPlace={status?.last_place || ''}
          />
        </div>
      </SidePanel>

      <RoadListPanel
        roads={roads}
        currentIndex={currentRoadIndex}
        onRoadSelect={handleRoadSelect}
        onClose={() => setIsRoadListOpen(false)}
        isOpen={isRoadListOpen}
        onPrevious={handlePreviousRoad}
        onNext={handleNextRoad}
      />
    </div>
  );
}

export default App;
