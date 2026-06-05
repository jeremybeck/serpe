import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { Filter, Loader2, MapPin, Search } from 'lucide-react';
import { loadRoads } from '../services/api';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';

const DiscoverMode = ({
  onRoadsLoaded,
  onLoadComplete,
  roadsCount = 0,
  currentPlace = ''
}) => {
  const [place, setPlace] = useState(currentPlace || 'Golden, CO, USA');
  const [minLength, setMinLength] = useState(5.0);
  const [minSpeed, setMinSpeed] = useState(20.0);
  const [loadingRoads, setLoadingRoads] = useState(false);
  const [error, setError] = useState(null);

  const placeChanged = currentPlace && place !== currentPlace;
  const roadsLoaded = roadsCount > 0 && !placeChanged;

  const handleLoadRoads = async () => {
    setLoadingRoads(true);
    setError(null);

    try {
      const result = await loadRoads({
        place,
        min_len: minLength,
        min_speed: minSpeed,
        max_roads: 1000
      });

      if (onRoadsLoaded) {
        onRoadsLoaded(result);
      }

      if (onLoadComplete) {
        onLoadComplete();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoadingRoads(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="text-center">
        <h3 className="text-2xl font-bold text-gray-900">Roads</h3>
        <p className="text-gray-600 mt-1">Load pre-ranked roads from PostGIS</p>
      </div>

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
        </CardContent>
      </Card>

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
            ) : roadsLoaded ? (
              'Reload Roads'
            ) : placeChanged ? (
              'Load New Location'
            ) : (
              'Load Roads'
            )}
          </Button>
        </CardContent>
      </Card>

      {error && (
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-lg"
        >
          {error}
        </motion.div>
      )}

      {!loadingRoads && !error && roadsLoaded && (
        <Card>
          <CardContent className="text-center py-8">
            <p className="text-gray-600 mb-2">
              <span className="font-semibold">{roadsCount}</span> roads loaded for{' '}
              <span className="font-semibold">{currentPlace}</span>
            </p>
          </CardContent>
        </Card>
      )}
    </div>
  );
};

export default DiscoverMode;
