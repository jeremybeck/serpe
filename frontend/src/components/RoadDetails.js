import React from 'react';
import { motion } from 'framer-motion';
import { MapPin, Clock, Gauge, Ruler, TrendingUp, RotateCcw } from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';

const RoadDetails = ({ details }) => {
  if (!details) return null;

  const { road_name, metrics, heatmap } = details;

  // Calculate color scale for complexity values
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

  const getComplexityGradient = (fd) => {
    if (fd < 1.1) return 'from-green-400 to-green-600';
    if (fd < 1.2) return 'from-orange-400 to-orange-600';
    if (fd < 1.3) return 'from-red-400 to-red-600';
    return 'from-purple-400 to-purple-600';
  };

  // Calculate color scale for curviness values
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

  return (
    <div className="space-y-6">
      {/* Road Name Header */}
      <div className="text-center">
        <h2 className="text-3xl font-bold text-gray-900 mb-2">{road_name}</h2>
        <div className="flex items-center justify-center gap-2 text-gray-600">
          <MapPin className="h-4 w-4" />
          <span>Road Details</span>
        </div>
      </div>

      {/* Metrics Grid */}
      <div className="grid grid-cols-2 gap-4">
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.1 }}
        >
          <Card>
            <CardContent className="p-4 text-center">
              <div className="flex items-center justify-center mb-2">
                <Ruler className="h-6 w-6 text-blue-600" />
              </div>
              <div className="text-2xl font-bold text-gray-900">{metrics.length_mi.toFixed(1)}</div>
              <div className="text-sm text-gray-600">Length (mi)</div>
            </CardContent>
          </Card>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
        >
          <Card>
            <CardContent className="p-4 text-center">
              <div className="flex items-center justify-center mb-2">
                <Gauge className="h-6 w-6 text-green-600" />
              </div>
              <div className="text-2xl font-bold text-gray-900">{metrics.avg_speed_mph.toFixed(1)}</div>
              <div className="text-sm text-gray-600">Avg Speed (mph)</div>
            </CardContent>
          </Card>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
        >
          <Card>
            <CardContent className="p-4 text-center">
              <div className="flex items-center justify-center mb-2">
                <Clock className="h-6 w-6 text-orange-600" />
              </div>
              <div className="text-2xl font-bold text-gray-900">{metrics.drive_time_min.toFixed(1)}</div>
              <div className="text-sm text-gray-600">Drive Time (min)</div>
            </CardContent>
          </Card>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.4 }}
        >
          <Card>
            <CardContent className="p-4 text-center">
              <div className="flex items-center justify-center mb-2">
                <TrendingUp className="h-6 w-6 text-purple-600" />
              </div>
              <div className="text-2xl font-bold text-gray-900">{metrics.fd_overall.toFixed(3)}</div>
              <div className="text-sm text-gray-600">Complexity</div>
            </CardContent>
          </Card>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.5 }}
        >
          <Card>
            <CardContent className="p-4 text-center">
              <div className="flex items-center justify-center mb-2">
                <RotateCcw className="h-6 w-6 text-indigo-600" />
              </div>
                              <div className="text-2xl font-bold text-gray-900">{metrics.peak_curvature?.toFixed(6) || 'N/A'}</div>
                <div className="text-sm text-gray-600">Curviness</div>
            </CardContent>
          </Card>
        </motion.div>
      </div>

      {/* Complexity Analysis */}
      <motion.div
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ delay: 0.7 }}
      >
        <Card>
          <CardHeader>
            <CardTitle className="text-lg">Complexity Analysis</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
                              <div className="flex items-center justify-between">
                  <span className="text-sm text-gray-700">
                    Complexity: {metrics.fd_overall.toFixed(3)}
                  </span>
                  <span className={`text-xs text-white px-3 py-1 rounded-full ${getComplexityColor(metrics.fd_overall)}`}>
                    {getComplexityLabel(metrics.fd_overall)}
                  </span>
                </div>
              <div className="space-y-2">
                <div className="flex justify-between text-sm text-gray-600">
                  <span>Simple</span>
                  <span>Complex</span>
                </div>
                <div className="w-full h-3 bg-gray-200 rounded-full overflow-hidden">
                  <div
                    className={`h-full bg-gradient-to-r ${getComplexityGradient(metrics.fd_overall)} rounded-full transition-all duration-500`}
                    style={{ width: `${Math.min((metrics.fd_overall - 1) * 100, 100)}%` }}
                  />
                </div>
              </div>
            </div>

            {metrics.peak_curvature && (
              <>
                <div className="flex items-center justify-between">
                  <span className="text-sm text-gray-700">
                    Curviness: {metrics.peak_curvature?.toFixed(6) || 'N/A'}
                  </span>
                  <span className={`text-xs text-white px-3 py-1 rounded-full ${getCurvinessColor(metrics.peak_curvature)}`}>
                    {getCurvinessLabel(metrics.peak_curvature)}
                  </span>
                </div>
                <div className="space-y-2">
                  <div className="flex justify-between text-sm text-gray-600">
                    <span>Straight</span>
                    <span>Curvy</span>
                  </div>
                  <div className="w-full h-3 bg-gray-200 rounded-full overflow-hidden">
                    <div
                      className={`h-full bg-gradient-to-r ${getCurvinessColor(metrics.peak_curvature)} rounded-full transition-all duration-500`}
                      style={{ width: `${Math.min(metrics.peak_curvature * 6000, 100)}%` }}
                    />
                  </div>
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </motion.div>

      {/* Heatmap Legend */}
      {heatmap && heatmap.length > 0 && (
        <motion.div
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.8 }}
        >
          <Card>
            <CardHeader>
              <CardTitle className="text-lg">Curvature Heatmap</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-sm text-gray-600">
                The map above shows road spans colored by local curvature on a fixed scale. 
                Warmer colors indicate twistier sections.
              </p>
              
              {/* Enhanced color scale with actual values */}
              <div className="space-y-2">
                <div className="flex justify-between text-sm text-gray-600">
                  <span>Straight</span>
                  <span>Twisty</span>
                </div>
                <div
                  className="h-4 rounded-lg"
                  style={{ background: 'linear-gradient(to right, #2563eb 0%, #7c3aed 15%, #facc15 45%, #f97316 72%, #dc2626 100%)' }}
                />
                
                {/* Show actual FD range */}
                {heatmap.length > 0 && (
                  <div className="text-xs text-gray-500 text-center space-y-1">
                    <div>FD Range: {Math.min(...heatmap.map(h => h.fd)).toFixed(3)} - {Math.max(...heatmap.map(h => h.fd)).toFixed(3)}</div>
                    {heatmap[0].curvature !== undefined && (
                      <div>Curvature Range: {Math.min(...heatmap.map(h => h.curvature)).toFixed(6)} - {Math.max(...heatmap.map(h => h.curvature)).toFixed(6)}</div>
                    )}
                    {heatmap[0].curvature_score !== undefined && (
                      <div>Curvature Score: {Math.min(...heatmap.map(h => h.curvature_score)).toFixed(3)} - {Math.max(...heatmap.map(h => h.curvature_score)).toFixed(3)}</div>
                    )}
                  </div>
                )}
                
                {/* Show color distribution */}
                <div className="text-xs text-gray-500 space-y-1">
                  <div>Segments: {heatmap.length}</div>
                  <div>Unique Colors: {new Set(heatmap.map(h => h.color)).size}</div>
                  {heatmap.length > 0 && (
                    <>
                      <div>Curvature Variation: {Math.max(...heatmap.map(h => h.curvature)) - Math.min(...heatmap.map(h => h.curvature)) > 0.001 ? 'Good' : 'Low - may appear solid'}</div>
                      {heatmap[0].curvature_score !== undefined && (
                        <div>Score Variation: {Math.max(...heatmap.map(h => h.curvature_score)) - Math.min(...heatmap.map(h => h.curvature_score)) > 0.1 ? 'Good' : 'Low - may appear solid'}</div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </CardContent>
          </Card>
        </motion.div>
      )}
    </div>
  );
};

export default RoadDetails; 
