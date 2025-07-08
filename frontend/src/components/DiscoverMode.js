import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { Search, MapPin, Filter, Loader2 } from 'lucide-react';
import { discoverRoads, getRoadDetails, loadRoads, getAllRoads } from '../services/api';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';

const DiscoverMode = ({ 
  onRoadSelect, 
  onRoadDetails, 
  onDiscoveredRoads, 
  onDiscoveryComplete, 
  onAllRoadsLoaded,
  isPreviewMode = false,
  allRoadsCount = 0,
  currentPlace = ''
}) => {
  const [place, setPlace] = useState(currentPlace || 'Golden, CO, USA');
  const [minLength, setMinLength] = useState(5.0);
  const [minSpeed, setMinSpeed] = useState(20.0);
  const [peakWindow, setPeakWindow] = useState(1.0);
  const [loading, setLoading] = useState(false);
  const [loadingRoads, setLoadingRoads] = useState(false);
  const [error, setError] = useState(null);
  
  // Use the app state to determine if roads are loaded
  const roadsLoaded = isPreviewMode && allRoadsCount > 0;
  
  // Check if the current place input differs from the loaded place
  const placeChanged = currentPlace && place !== currentPlace;
  
  // Allow loading if no roads are loaded OR if the place has changed
  const canLoadRoads = !roadsLoaded || placeChanged;

  const handleLoadRoads = async () => {
    setLoadingRoads(true);
    setError(null);
    try {
      await loadRoads(place); // Always use inclusive backend filter
      const allRoads = await getAllRoads();
      if (onAllRoadsLoaded) {
        onAllRoadsLoaded(allRoads);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoadingRoads(false);
    }
  };

  const handleDiscover = async () => {
    if (!roadsLoaded) {
      setError('Please load roads first');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const discoveredRoads = await discoverRoads({
        min_len: minLength,
        min_speed: minSpeed,
        peak_window: peakWindow
      });
      
      // Pass discovered roads back to parent
      if (onDiscoveredRoads) {
        onDiscoveredRoads(discoveredRoads);
      }
      
      // Close the side panel after successful discovery
      if (onDiscoveryComplete) {
        onDiscoveryComplete();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h3 className="text-2xl font-bold text-gray-900">🔍 Discover Mode</h3>
        <p className="text-gray-600 mt-1">Find the twistiest roads automatically</p>
      </div>

      {/* Place Input */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <MapPin className="h-5 w-5" />
            Location
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 h-4 w-4 text-gray-400" />
            <input
              className="w-full pl-10 pr-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              type="text"
              value={place}
              onChange={e => setPlace(e.target.value)}
              placeholder="e.g., Golden, CO, USA"
            />
          </div>
          <Button
            onClick={handleLoadRoads}
            disabled={loadingRoads}
            className="w-full"
          >
            {loadingRoads ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Loading Roads...
              </>
            ) : roadsLoaded && !placeChanged ? (
              <>
                <div className="text-green-500 mr-2">✅</div>
                Roads Loaded
              </>
            ) : placeChanged ? (
              <>
                <MapPin className="mr-2 h-4 w-4" />
                Load New Location
              </>
            ) : (
              'Load Roads'
            )}
          </Button>
        </CardContent>
      </Card>

      {/* Filters */}
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-lg">
            <Filter className="h-5 w-5" />
            Filters
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Min Length: {minLength} mi
            </label>
            <input
              type="range"
              min={1.0}
              max={20.0}
              step={0.5}
              value={minLength}
              onChange={e => setMinLength(Number(e.target.value))}
              className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
            />
          </div>
          
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Min Speed: {minSpeed} mph
            </label>
            <input
              type="range"
              min={10.0}
              max={80.0}
              step={5.0}
              value={minSpeed}
              onChange={e => setMinSpeed(Number(e.target.value))}
              className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
            />
          </div>
          
          <div>
            <label className="block text-sm font-medium text-gray-700 mb-2">
              Peak Window: {peakWindow} mi
            </label>
            <input
              type="range"
              min={0.5}
              max={5.0}
              step={0.1}
              value={peakWindow}
              onChange={e => setPeakWindow(Number(e.target.value))}
              className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
            />
          </div>

          <Button
            onClick={handleDiscover}
            disabled={loading || !roadsLoaded}
            className="w-full"
          >
            {loading ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                Discovering Roads...
              </>
            ) : (
              'Discover Top Roads'
            )}
          </Button>
        </CardContent>
      </Card>

      {/* Error */}
      {error && (
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-lg"
        >
          {error}
        </motion.div>
      )}

      {/* Success Message */}
      {!loading && !error && roadsLoaded && (
        <Card>
          <CardContent className="text-center py-8">
            <div className="text-green-500 mb-2">✅</div>
            <p className="text-gray-600 mb-2">
              Roads loaded for <span className="font-semibold">{currentPlace}</span>
            </p>
            {placeChanged && (
              <p className="text-sm text-blue-600">
                Enter a new location above to load different roads
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {/* Empty State */}
      {!roadsLoaded && !loading && !error && (
        <Card>
          <CardContent className="text-center py-8">
            <div className="text-gray-400 mb-2">🗺️</div>
            <p className="text-gray-600">
              Enter a place and click "Load Roads" to get started.
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
};

export default DiscoverMode; 