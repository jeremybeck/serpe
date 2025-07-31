#!/bin/bash

# Start the Flask API server
echo "Starting Serpe API server..."
cd "$(dirname "$0")"
python api/main.py &
API_PID=$!

# Wait a moment for the API to start
sleep 2

# Start the React development server
echo "Starting React development server..."
cd ../frontend
npm start &
REACT_PID=$!

# Function to cleanup on exit
cleanup() {
    echo "Shutting down servers..."
    kill $API_PID 2>/dev/null
    kill $REACT_PID 2>/dev/null
    exit 0
}

# Set up signal handlers
trap cleanup SIGINT SIGTERM

# Wait for both processes
wait

echo "Services started!"
echo "API: http://localhost:5050"
echo "Frontend: http://localhost:3000"
echo ""
echo "Press Ctrl+C to stop both services" 