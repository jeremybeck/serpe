# Serpe - Road Discovery Application

A web application for discovering twisty roads using PostGIS-backed road data, OSMnx fallback tooling, and fractal dimension analysis.

## Project Structure

```
serpe/
├── backend/                 # Backend Flask API
│   ├── api/                # API endpoints
│   │   └── main.py         # Main Flask application
│   ├── core/               # Core processing modules
│   │   ├── fetch_roads.py  # OSMnx road fetching
│   │   ├── discover.py     # Road discovery algorithms
│   │   └── fractal.py      # Fractal dimension calculations
│   ├── utils/              # Utility functions
│   │   ├── optimization_utils.py
│   │   └── PERFORMANCE_OPTIMIZATION.md
│   ├── requirements.txt    # Python dependencies
│   └── start.sh           # Backend start script
├── frontend/               # React frontend
│   ├── src/               # React source code
│   ├── public/            # Static assets
│   ├── package.json       # Node.js dependencies
│   └── src/index.css      # Tailwind v4 theme tokens
├── archived/              # Old/experimental code
└── start.sh              # Main start script
```

## Quick Start

### Prerequisites

- Python 3.8+
- Node.js 24+ (24.3.0 is pinned for the frontend/Render build)
- npm or yarn
- Docker Desktop for the default local PostGIS database

### Installation

1. **Install Python dependencies:**
   ```bash
   cd backend
   pip install -r requirements.txt
   ```

   For backend test development, install the dev requirements instead:
   ```bash
   cd backend
   pip install -r requirements-dev.txt
   ```

2. **Install Node.js dependencies:**
   ```bash
   cd frontend
   npm install
   ```

### Running the Application

**Option 1: Use the main start script (recommended)**
```bash
docker compose up -d postgis
./start.sh
```

By default, `./start.sh` runs the backend against the local Docker PostGIS database at `postgresql://serpe:serpe_dev_password@localhost:5432/serpe`.

**Option 2: Start services manually**

1. Start PostGIS:
   ```bash
   docker compose up -d postgis
   ```

2. Start the Flask API:
   ```bash
   cd backend
   DATABASE_URL="postgresql://serpe:serpe_dev_password@localhost:5432/serpe" python api/main.py
   ```

3. In a new terminal, start the React app:
   ```bash
   cd frontend
   npm run dev
   ```

The application will be available at:
- Frontend: http://localhost:3000
- API: http://localhost:5050

### Local PostGIS

Serpe defaults to a local Dockerized PostGIS database for backend and pipeline development. See `docs/local-postgis.md` for startup, health checks, migration notes, data loading, fallback overrides, and reset commands.

## Features

- **Road Discovery**: Find twisty roads based on fractal dimension analysis
- **Interactive Map**: View roads on an interactive map with Leaflet
- **Road Details**: Get detailed metrics and geometry for selected roads
- **Performance Optimized**: Caching and early filtering for better performance
- **Responsive UI**: Modern UI with Tailwind CSS and Framer Motion

## API Endpoints

- `POST /api/load-roads` - Load road bounds/data for a place
- `GET /api/road-names` - Get list of available road names
- `POST /api/discover-roads` - Discover twisty roads
- `POST /api/road-details` - Get detailed road information
- `GET /api/status` - Get application status
- `POST /api/clear-cache` - Clear the graph cache

## Performance Optimization

The application includes several performance optimizations:

1. **Caching**: Downloaded OSM graphs are cached to avoid re-downloading
2. **Early Filtering**: Roads are pre-filtered before expensive calculations
3. **Batch Processing**: Roads are processed in batches for better responsiveness
4. **Adaptive Parameters**: Different settings for urban vs rural areas

See `backend/utils/PERFORMANCE_OPTIMIZATION.md` for detailed optimization strategies.

## Development

### Backend Development

The backend is organized into:
- **Core modules**: Core road processing and analysis functions
- **API layer**: Flask endpoints and request handling
- **Utils**: Optimization and utility functions

Run backend tests from the repository root:
```bash
python -m unittest discover backend
python -m pytest backend
```

The live heatmap API smoke test requires a running Flask API and is skipped by default under pytest. Run it with `SERPE_RUN_LIVE_API_TESTS=1` when `http://localhost:5050` is available.

### Frontend Development

The frontend uses:
- React with hooks for state management
- Tailwind CSS for styling
- Framer Motion for animations
- Leaflet for map display
- Axios for API communication

## Troubleshooting

### Common Issues

1. **Port already in use**: Kill existing processes or change ports
2. **Import errors**: Make sure all dependencies are installed
3. **CORS issues**: The API includes CORS headers, but check browser console
4. **Slow performance**: Use caching and adjust parameters in optimization utils

### Performance Tips

- Use the caching system for repeated queries
- Adjust `max_roads` parameter for faster discovery
- Use appropriate distance settings for your area type
- Clear cache if you encounter stale data issues

## License

This project is for educational and research purposes.
