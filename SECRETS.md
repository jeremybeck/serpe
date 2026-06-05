# Secrets Management

This document explains how to manage secrets and API keys for the Serpe application.

## Overview

Serpe uses a `secrets.toml` file for local development and environment variables for production deployment. This keeps sensitive data out of version control while providing flexibility for different environments.

## Local Development Setup

### 1. Create Your Secrets File

Copy the template and fill in your actual values:

```bash
cp secrets.toml.example secrets.toml
```

### 2. Configure Your API Keys

Edit `secrets.toml` with your actual API keys:

```toml
[openrouteservice]
api_key = "your_actual_api_key_here"
base_url = "https://api.openrouteservice.org/v2"

[development]
debug = true
log_level = "INFO"
```

### 3. Get API Keys

#### OpenRouteService (Recommended)
1. Go to [OpenRouteService Sign Up](https://openrouteservice.org/sign-up/)
2. Create a free account
3. Get your API key from the dashboard
4. The Standard plan is free and includes geocoding limits suitable for light usage.

#### Alternative Services
- **Mapbox**: [Sign up here](https://account.mapbox.com/auth/signup/) (100k requests/month free)
- **GraphHopper**: [Sign up here](https://www.graphhopper.com/dashboard/#/register) (1,500 requests/day free)

## Production Deployment

For production, use environment variables instead of the secrets file:

```bash
# Set environment variables
export OPENROUTESERVICE_API_KEY="your_api_key_here"
export OPENROUTESERVICE_BASE_URL="https://api.openrouteservice.org/v2"
export SERPE_GEOCODER_PROVIDER="openrouteservice"
export SERPE_GEOCODE_MIN_BOUNDS_RADIUS_KM="50"
export DEVELOPMENT_DEBUG="false"
export DEVELOPMENT_LOG_LEVEL="WARNING"
```

`POST /api/load-roads` uses OpenRouteService geocoding in production to convert a place name into a bounding box before querying PostGIS. Set `OPENROUTESERVICE_API_KEY` on Render's `serpe-api` service; do not expose it in frontend environment variables.

## Using Secrets in Code

```python
from utils.secrets import secrets, get_secret

# Get OpenRouteService API key
api_key = secrets.get_openrouteservice_key()

# Or use the generic getter
api_key = get_secret('openrouteservice.api_key')

# Check if debug mode is enabled
if secrets.is_debug_mode():
    print("Debug mode enabled")
```

## Security Notes

- ✅ `secrets.toml` is in `.gitignore` and will not be committed
- ✅ Environment variables take precedence over the secrets file
- ✅ Never commit API keys to version control
- ✅ Use different API keys for development and production

## Troubleshooting

### "Secrets file not found" warning
This is normal if you're using environment variables or haven't created the secrets file yet.

### API key not working
1. Verify your API key is correct
2. Check your service's rate limits
3. Ensure the service is available in your region

### Environment variables not working
Make sure the environment variable names match the expected format:
- `openrouteservice.api_key` → `OPENROUTESERVICE_API_KEY`
- `development.debug` → `DEVELOPMENT_DEBUG`
