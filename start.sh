#!/bin/bash

# Main start script for Serpe application
echo "Starting Serpe application..."

# Make sure we're in the project root
cd "$(dirname "$0")"

# Start the backend services
exec ./backend/start.sh
