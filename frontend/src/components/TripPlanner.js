import React, { useState } from 'react';
import { motion } from 'framer-motion';
import { MapPin, Navigation, Route, Clock, TrendingUp, Car } from 'lucide-react';
import { Button } from './ui/button.jsx';
import { planTrip } from '../services/api';

const TripPlanner = ({ onTripPlanned, onClose }) => {
  const [origin, setOrigin] = useState('');
  const [destination, setDestination] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [tripData, setTripData] = useState(null);
  
  // Advanced settings
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [minRoadLength, setMinRoadLength] = useState(7.0);
  const [minSpeed, setMinSpeed] = useState(35.0);
  const [maxDetour, setMaxDetour] = useState(20.0);
  const [maxFunRoads, setMaxFunRoads] = useState(10);

  const handlePlanTrip = async () => {
    if (!origin.trim() || !destination.trim()) {
      setError('Please enter both origin and destination');
      return;
    }

    setIsLoading(true);
    setError(null);

    try {
      const tripParams = {
        origin: origin.trim(),
        destination: destination.trim(),
        min_road_length_mi: minRoadLength,
        min_speed_kph: minSpeed * 1.60934, // Convert mph to km/h for API
        max_detour_mi: maxDetour,
        max_fun_roads: maxFunRoads
      };

      const result = await planTrip(tripParams);
      console.log('Trip planner result:', result);
      setTripData(result);
      
      if (onTripPlanned) {
        onTripPlanned(result);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setIsLoading(false);
    }
  };

  const handleReset = () => {
    setOrigin('');
    setDestination('');
    setError(null);
    setTripData(null);
    setShowAdvanced(false);
  };

  return (
    <div className="p-6 max-w-2xl mx-auto">
      <div className="mb-6">
        <h2 className="text-2xl font-bold text-gray-900 mb-2">Trip Planner</h2>
        <p className="text-gray-600">
          Find the most enjoyable route between two points with fun roads along the way.
        </p>
      </div>

      {!tripData ? (
        <div className="space-y-6">
          {/* Origin and Destination Inputs */}
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                <MapPin className="inline h-4 w-4 mr-1" />
                Origin
              </label>
              <input
                type="text"
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
                placeholder="Enter starting address or location"
                className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              />
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-700 mb-2">
                <Navigation className="inline h-4 w-4 mr-1" />
                Destination
              </label>
              <input
                type="text"
                value={destination}
                onChange={(e) => setDestination(e.target.value)}
                placeholder="Enter destination address or location"
                className="w-full px-3 py-2 border border-gray-300 rounded-md focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent"
              />
            </div>
          </div>

          {/* Advanced Settings */}
          <div>
            <button
              type="button"
              onClick={() => setShowAdvanced(!showAdvanced)}
              className="text-sm text-blue-600 hover:text-blue-800 flex items-center"
            >
              <TrendingUp className="h-4 w-4 mr-1" />
              {showAdvanced ? 'Hide' : 'Show'} Advanced Settings
            </button>

            {showAdvanced && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                className="mt-4 p-4 bg-gray-50 rounded-md space-y-4"
              >
                <div className="space-y-4">
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      Min Road Length: {minRoadLength} mi
                    </label>
                    <input
                      type="range"
                      min={1.0}
                      max={15.0}
                      step={0.5}
                      value={minRoadLength}
                      onChange={(e) => setMinRoadLength(Number(e.target.value))}
                      className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
                    />
                  </div>
                  
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      Min Speed: {minSpeed} mph
                    </label>
                    <input
                      type="range"
                      min={15.0}
                      max={80.0}
                      step={5.0}
                      value={minSpeed}
                      onChange={(e) => setMinSpeed(Number(e.target.value))}
                      className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
                    />
                  </div>
                  
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      Max Detour: {maxDetour} mi
                    </label>
                    <input
                      type="range"
                      min={5.0}
                      max={50.0}
                      step={5.0}
                      value={maxDetour}
                      onChange={(e) => setMaxDetour(Number(e.target.value))}
                      className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
                    />
                  </div>
                  
                  <div>
                    <label className="block text-sm font-medium text-gray-700 mb-2">
                      Max Fun Roads: {maxFunRoads}
                    </label>
                    <input
                      type="range"
                      min={1}
                      max={20}
                      step={1}
                      value={maxFunRoads}
                      onChange={(e) => setMaxFunRoads(Number(e.target.value))}
                      className="w-full h-2 bg-gray-200 rounded-lg appearance-none cursor-pointer slider"
                    />
                  </div>
                </div>
              </motion.div>
            )}
          </div>

          {/* Error Message */}
          {error && (
            <div className="bg-red-50 border border-red-200 text-red-800 px-4 py-3 rounded-md">
              {error}
            </div>
          )}

          {/* Action Buttons */}
          <div className="flex gap-3">
            <Button
              onClick={handlePlanTrip}
              disabled={isLoading || !origin.trim() || !destination.trim()}
              className="flex-1"
            >
              {isLoading ? (
                <>
                  <div className="animate-spin rounded-full h-4 w-4 border-b-2 border-white mr-2"></div>
                  Planning Trip...
                </>
              ) : (
                <>
                  <Route className="h-4 w-4 mr-2" />
                  Plan Trip
                </>
              )}
            </Button>
            <Button
              variant="outline"
              onClick={handleReset}
              disabled={isLoading}
            >
              Reset
            </Button>
          </div>
        </div>
      ) : (
        /* Trip Results */
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          className="space-y-6"
        >
          {/* Trip Summary */}
          <div className="bg-blue-50 border border-blue-200 rounded-lg p-4">
            <h3 className="text-lg font-semibold text-blue-900 mb-2">
              Trip Summary
            </h3>
            <div className="grid grid-cols-2 gap-4 text-sm">
              <div>
                <span className="text-blue-700 font-medium">Total Distance:</span>
                <span className="ml-2">{tripData.summary.total_distance_mi.toFixed(1)} miles</span>
              </div>
              <div>
                <span className="text-blue-700 font-medium">Fun Roads Found:</span>
                <span className="ml-2">{tripData.summary.fun_roads_count}</span>
              </div>
              <div>
                <span className="text-blue-700 font-medium">Detour:</span>
                <span className="ml-2">{tripData.summary.detour_percentage.toFixed(1)}%</span>
              </div>
              <div>
                <span className="text-blue-700 font-medium">Avg Fun Factor:</span>
                <span className="ml-2">{tripData.summary.avg_fun_factor.toFixed(2)}</span>
              </div>
            </div>
            <p className="text-blue-800 mt-3 font-medium">{tripData.summary.summary}</p>
          </div>

          {/* Fun Roads List */}
          {tripData.fun_roads.length > 0 && (
            <div>
              <h3 className="text-lg font-semibold text-gray-900 mb-3">
                Fun Roads Along Your Route
              </h3>
              <div className="space-y-3">
                {tripData.fun_roads.map((road, index) => (
                  <div
                    key={index}
                    className="bg-white border border-gray-200 rounded-lg p-4 hover:shadow-md transition-shadow"
                  >
                    <div className="flex justify-between items-start mb-2">
                      <h4 className="font-semibold text-gray-900">{road.road_name}</h4>
                      <span className="text-sm text-gray-500">
                        {road.distance_to_route.toFixed(1)} mi from route
                      </span>
                    </div>
                    <div className="grid grid-cols-3 gap-4 text-sm">
                      <div>
                        <span className="text-gray-600">Length:</span>
                        <span className="ml-1 font-medium">{road.length_mi.toFixed(1)} mi</span>
                      </div>
                      <div>
                        <span className="text-gray-600">Fun Factor:</span>
                        <span className="ml-1 font-medium">{road.fd_overall.toFixed(2)}</span>
                      </div>
                      <div>
                        <span className="text-gray-600">Peak Fun:</span>
                        <span className="ml-1 font-medium">{road.fd_peak.toFixed(2)}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Action Buttons */}
          <div className="flex gap-3">
            <Button
              onClick={() => {
                if (onTripPlanned) {
                  onTripPlanned(tripData);
                }
              }}
              className="flex-1"
            >
              <Car className="h-4 w-4 mr-2" />
              View on Map
            </Button>
            <Button
              variant="outline"
              onClick={handleReset}
            >
              Plan New Trip
            </Button>
            {onClose && (
              <Button
                variant="outline"
                onClick={onClose}
              >
                Close
              </Button>
            )}
          </div>
        </motion.div>
      )}
    </div>
  );
};

export default TripPlanner; 