import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { X, MapPin, Clock, Gauge, Ruler, TrendingUp, RotateCcw } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from './card';
import { Button } from './button';

const RoadDetailsPopover = ({ details, isOpen, onClose, position = { x: 0, y: 0 }, isPreviewMode = false }) => {
  if (!details) return null;

  // Handle both data structures: metrics object and direct properties
  const { road_name, heatmap } = details;
  const metrics = details.metrics || details; // Use metrics object if available, otherwise use details directly

  const getComplexityColor = (fd) => {
    if (fd < 1.1) return 'bg-green-500';
    if (fd < 1.2) return 'bg-orange-500';
    if (fd < 1.3) return 'bg-red-500';
    return 'bg-purple-600';
  };

  const getComplexityLabel = (fd) => {
    if (fd < 1.1) return 'Simple';
    if (fd < 1.2) return 'Moderate';
    if (fd < 1.3) return 'Complex';
    return 'Very Complex';
  };

  const getCurvinessColor = (curvature) => {
    if (curvature < 0.002) return 'bg-green-500';
    if (curvature < 0.008) return 'bg-orange-500';
    if (curvature < 0.015) return 'bg-red-500';
    return 'bg-purple-600';
  };

  const getCurvinessLabel = (curvature) => {
    if (curvature < 0.002) return 'Straight';
    if (curvature < 0.008) return 'Moderate';
    if (curvature < 0.015) return 'Curvy';
    return 'Very Curvy';
  };

  // Smart positioning to prevent popover from going off-screen
  const getSmartPosition = () => {
    const popoverWidth = 320; // Approximate width of popover
    const popoverHeight = 200; // Approximate height of popover
    const margin = 20;
    
    let x = position.x;
    let y = position.y;
    
    // Ensure we have valid coordinates
    if (typeof x !== 'number' || typeof y !== 'number' || isNaN(x) || isNaN(y)) {
      // Fallback to center of screen if position is invalid
      x = (window.innerWidth - popoverWidth) / 2;
      y = (window.innerHeight - popoverHeight) / 2;
    }
    
    // Adjust horizontal position if popover would go off-screen
    if (x + popoverWidth > window.innerWidth - margin) {
      x = window.innerWidth - popoverWidth - margin;
    }
    if (x < margin) {
      x = margin;
    }
    
    // Adjust vertical position if popover would go off-screen
    if (y + popoverHeight > window.innerHeight - margin) {
      y = window.innerHeight - popoverHeight - margin;
    }
    if (y < margin) {
      y = margin;
    }
    
    return { x, y };
  };

  const smartPosition = getSmartPosition();

  // Convert speed from km/h to mph if needed
  const getSpeedMph = () => {
    if (metrics.avg_speed_mph !== undefined) {
      return metrics.avg_speed_mph;
    }
    if (metrics.avg_speed_kph !== undefined) {
      return metrics.avg_speed_kph * 0.621371; // Convert km/h to mph
    }
    return 0;
  };

  // Get drive time in minutes
  const getDriveTimeMin = () => {
    if (metrics.drive_time_min !== undefined) {
      return metrics.drive_time_min;
    }
    // Calculate from length and speed if available
    if (metrics.length_mi && getSpeedMph() > 0) {
      return (metrics.length_mi / getSpeedMph()) * 60;
    }
    return 0;
  };

  const getPeakCurvature = () => {
    return metrics.peak_curvature ?? metrics.curvature_peak ?? null;
  };

  const peakCurvature = getPeakCurvature();

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.div
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={{ opacity: 0, scale: 0.95 }}
          transition={{ duration: 0.2 }}
          className="fixed z-50 max-w-sm"
          style={{
            left: smartPosition.x,
            top: smartPosition.y
          }}
        >
          <Card className="shadow-2xl border-0">
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between">
                <CardTitle className="text-lg font-semibold truncate">{road_name}</CardTitle>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={onClose}
                  className="h-6 w-6"
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
            </CardHeader>
            
            <CardContent className="pt-0">
              {isPreviewMode ? (
                /* Preview Mode: Minimal info */
                <div className="space-y-2">
                  <div className="flex items-center gap-2 text-sm text-gray-600">
                    <Ruler className="h-4 w-4" />
                    <span>{metrics.length_mi ? metrics.length_mi.toFixed(1) : 'N/A'} mi</span>
                  </div>
                  <div className="flex items-center gap-2 text-sm text-gray-600">
                    <Gauge className="h-4 w-4" />
                    <span>{getSpeedMph() ? getSpeedMph().toFixed(1) : 'N/A'} mph</span>
                  </div>
                  <div className="flex items-center gap-2 text-sm text-gray-600">
                    <TrendingUp className="h-4 w-4" />
                    <span>Complexity: {metrics.fd_overall ? metrics.fd_overall.toFixed(3) : 'N/A'}</span>
                  </div>
                  {peakCurvature && (
                    <div className="flex items-center gap-2 text-sm text-gray-600">
                      <RotateCcw className="h-4 w-4" />
                      <span>Curviness: {peakCurvature.toFixed(6)}</span>
                    </div>
                  )}
                </div>
              ) : (
                /* Discovery Mode: Full metrics */
                <>
                  {/* Compact Metrics */}
                  <div className="grid grid-cols-2 gap-3 mb-4">
                    <div className="flex items-center gap-2 text-sm">
                      <Ruler className="h-4 w-4 text-blue-600" />
                      <div>
                        <div className="font-semibold">{metrics.length_mi ? metrics.length_mi.toFixed(1) : 'N/A'} mi</div>
                        <div className="text-xs text-gray-500">Length</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 text-sm">
                      <Gauge className="h-4 w-4 text-green-600" />
                      <div>
                        <div className="font-semibold">{getSpeedMph() ? getSpeedMph().toFixed(1) : 'N/A'} mph</div>
                        <div className="text-xs text-gray-500">Speed</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 text-sm">
                      <Clock className="h-4 w-4 text-orange-600" />
                      <div>
                        <div className="font-semibold">{metrics.drive_time_min ? metrics.drive_time_min.toFixed(1) : 'N/A'} min</div>
                        <div className="text-xs text-gray-500">Time</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 text-sm">
                      <TrendingUp className="h-4 w-4 text-purple-600" />
                      <div>
                        <div className="font-semibold">{metrics.fd_overall ? metrics.fd_overall.toFixed(3) : 'N/A'}</div>
                        <div className="text-xs text-gray-500">Complexity</div>
                      </div>
                    </div>
                  </div>

                  {/* Complexity and Curviness Indicators */}
                  <div className="space-y-3">
                    <div className="space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs text-gray-600">Complexity</span>
                        <span className={`text-xs text-white px-2 py-1 rounded-full ${getComplexityColor(metrics.fd_overall || 1)}`}>
                          {getComplexityLabel(metrics.fd_overall || 1)}
                        </span>
                      </div>
                      <div className="w-full h-2 bg-gray-200 rounded-full overflow-hidden">
                        <div
                          className={`h-full bg-gradient-to-r ${getComplexityColor(metrics.fd_overall || 1)} rounded-full transition-all duration-500`}
                          style={{ width: `${Math.min(((metrics.fd_overall || 1) - 1) * 100, 100)}%` }}
                        />
                      </div>
                    </div>

                    {peakCurvature && (
                      <div className="space-y-2">
                        <div className="flex items-center justify-between">
                          <span className="text-xs text-gray-600">Curviness</span>
                          <span className={`text-xs text-white px-2 py-1 rounded-full ${getCurvinessColor(peakCurvature)}`}>
                            {getCurvinessLabel(peakCurvature)}
                          </span>
                        </div>
                        <div className="w-full h-2 bg-gray-200 rounded-full overflow-hidden">
                          <div
                            className={`h-full bg-gradient-to-r ${getCurvinessColor(peakCurvature)} rounded-full transition-all duration-500`}
                            style={{ width: `${Math.min(peakCurvature * 6000, 100)}%` }}
                          />
                        </div>
                      </div>
                    )}
                  </div>

                </>
              )}
            </CardContent>
          </Card>
        </motion.div>
      )}
    </AnimatePresence>
  );
};

export default RoadDetailsPopover; 
