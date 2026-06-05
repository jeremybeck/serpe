import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { ChevronLeft, ChevronRight, MapPin, Navigation, X } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from './card';
import { Button } from './button';

const RoadListPanel = ({ 
  roads, 
  currentIndex, 
  onRoadSelect, 
  onClose, 
  isOpen,
  onPrevious,
  onNext 
}) => {
  if (!roads || roads.length === 0) return null;

  const currentRoad = roads[currentIndex] || roads[0];
  const formatNumber = (value, digits = 1) => Number(value || 0).toFixed(digits);
  const speedMph = (road) => Number(road.avg_speed_kph || 0) * 0.621371;
  const score = (road) => Number(road.score || road.fd_peak || road.fd_overall || 0);

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.div
          initial={{ x: '100%' }}
          animate={{ x: 0 }}
          exit={{ x: '100%' }}
          transition={{ type: "spring", damping: 25, stiffness: 200 }}
          className="fixed right-0 top-0 h-full w-80 max-w-[90vw] bg-white shadow-xl z-50 border-l flex flex-col"
        >
          {/* Header */}
          <div className="flex items-center justify-between p-4 border-b">
            <h2 className="text-lg font-semibold">Ranked Roads</h2>
            <Button
              variant="ghost"
              size="icon"
              onClick={onClose}
              className="h-8 w-8"
            >
              <X className="h-4 w-4" />
            </Button>
          </div>

          {/* Current Road Info */}
          <div className="p-4 border-b bg-gray-50">
            <div className="flex items-center justify-between mb-3">
              <h3 className="font-semibold text-gray-900">Current Road</h3>
              <span className="text-sm text-gray-500">
                {currentIndex + 1} of {roads.length}
              </span>
            </div>
            
            <Card>
              <CardContent className="p-4">
                <h4 className="font-semibold text-lg mb-2">{currentRoad.road_name}</h4>
                <div className="grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <div className="text-gray-500">Length</div>
                    <div className="font-semibold">{formatNumber(currentRoad.length_mi)} mi</div>
                  </div>
                  <div>
                    <div className="text-gray-500">Speed</div>
                    <div className="font-semibold">{formatNumber(speedMph(currentRoad))} mph</div>
                  </div>
                  <div>
                    <div className="text-gray-500">Score</div>
                    <div className="font-semibold">{formatNumber(score(currentRoad), 2)}</div>
                  </div>
                  <div>
                    <div className="text-gray-500">Curviness</div>
                    <div className="font-semibold">{currentRoad.curvature_peak ? formatNumber(currentRoad.curvature_peak, 6) : 'N/A'}</div>
                  </div>
                </div>
              </CardContent>
            </Card>

            {/* Navigation Controls */}
            <div className="flex gap-2 mt-4">
              <Button
                variant="outline"
                size="sm"
                onClick={onPrevious}
                disabled={currentIndex === 0}
                className="flex-1"
              >
                <ChevronLeft className="h-4 w-4 mr-1" />
                Previous
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={onNext}
                disabled={currentIndex === roads.length - 1}
                className="flex-1"
              >
                Next
                <ChevronRight className="h-4 w-4 ml-1" />
              </Button>
            </div>
          </div>

          {/* All Roads List */}
          <div className="flex-1 overflow-y-auto min-h-0">
            <div className="p-4">
              <h3 className="font-semibold mb-3">All Roads</h3>
              <div className="space-y-2">
                {roads.map((road, index) => (
                  <motion.div
                    key={road.id || `${road.road_name}-${index}`}
                    initial={{ opacity: 0, x: -20 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ delay: index * 0.05 }}
                  >
                    <button
                      className={`w-full text-left p-3 rounded-lg border transition-all ${
                        index === currentIndex
                          ? 'border-blue-500 bg-blue-50'
                          : 'border-gray-200 hover:bg-gray-50 hover:border-gray-300'
                      }`}
                      onClick={() => onRoadSelect(road, index, true)}
                    >
                      <div className="flex items-center justify-between">
                        <div className="flex-1">
                          <div className="font-semibold text-gray-900">
                            {index + 1}. {road.road_name}
                          </div>
                          <div className="text-sm text-gray-600 mt-1">
                            {formatNumber(road.length_mi)}mi • {formatNumber(speedMph(road))}mph • 
                            Score: {formatNumber(score(road), 2)}
                          </div>
                        </div>
                        {index === currentIndex && (
                          <Navigation className="h-4 w-4 text-blue-600" />
                        )}
                      </div>
                    </button>
                  </motion.div>
                ))}
              </div>
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};

export default RoadListPanel; 
