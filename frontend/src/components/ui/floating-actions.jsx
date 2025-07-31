import React from 'react';
import { motion } from 'framer-motion';
import { Filter, RotateCcw, Map, List, Route } from 'lucide-react';
import { Button } from './button';

const FloatingActions = ({ 
  onFilter, 
  onResetView, 
  onToggleList, 
  onToggleMap,
  onTripPlanner,
  showList = false,
  showMap = true 
}) => {
  return (
    <div className="fixed bottom-6 right-6 z-30 flex flex-col gap-3">
      {/* Filter Button */}
      <motion.div
        initial={{ scale: 0, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ delay: 0.1 }}
      >
        <Button
          size="icon"
          className="h-12 w-12 rounded-full shadow-lg bg-white border border-gray-200 hover:bg-gray-50 text-gray-700"
          onClick={onFilter}
        >
          <Filter className="h-5 w-5" />
        </Button>
      </motion.div>

      {/* Reset View Button */}
      <motion.div
        initial={{ scale: 0, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ delay: 0.2 }}
      >
        <Button
          size="icon"
          className="h-12 w-12 rounded-full shadow-lg bg-white border border-gray-200 hover:bg-gray-50 text-gray-700"
          onClick={onResetView}
        >
          <RotateCcw className="h-5 w-5" />
        </Button>
      </motion.div>

      {/* Trip Planner Button */}
      <motion.div
        initial={{ scale: 0, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ delay: 0.3 }}
      >
        <Button
          size="icon"
          className="h-12 w-12 rounded-full shadow-lg bg-green-600 hover:bg-green-700 text-white"
          onClick={onTripPlanner}
        >
          <Route className="h-5 w-5" />
        </Button>
      </motion.div>

      {/* Toggle Map/List Button */}
      <motion.div
        initial={{ scale: 0, opacity: 0 }}
        animate={{ scale: 1, opacity: 1 }}
        transition={{ delay: 0.4 }}
      >
        <Button
          size="icon"
          className="h-12 w-12 rounded-full shadow-lg bg-blue-600 hover:bg-blue-700 text-white"
          onClick={showMap ? onToggleList : onToggleMap}
        >
          {showMap ? <List className="h-5 w-5" /> : <Map className="h-5 w-5" />}
        </Button>
      </motion.div>
    </div>
  );
};

export default FloatingActions; 