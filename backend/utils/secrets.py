"""
Secrets management utility for Serpe.
Loads configuration from secrets.toml file for local development.
"""
import os
import tomllib
from pathlib import Path
from typing import Dict, Any, Optional
import logging

logger = logging.getLogger(__name__)

class SecretsManager:
    """Manages secrets and configuration for the application."""
    
    def __init__(self, secrets_file: str = "secrets.toml"):
        """
        Initialize the secrets manager.
        
        Args:
            secrets_file: Path to the secrets.toml file
        """
        # Try to find secrets.toml in the project root (parent of backend directory)
        if Path(secrets_file).exists():
            self.secrets_file = Path(secrets_file)
        else:
            # Look in parent directory (project root)
            parent_secrets = Path(__file__).parent.parent.parent / secrets_file
            if parent_secrets.exists():
                self.secrets_file = parent_secrets
            else:
                # Try current working directory
                cwd_secrets = Path.cwd().parent / secrets_file
                if cwd_secrets.exists():
                    self.secrets_file = cwd_secrets
                else:
                    self.secrets_file = Path(secrets_file)
        
        self._secrets = {}
        self._load_secrets()
    
    def _load_secrets(self):
        """Load secrets from the TOML file."""
        try:
            if self.secrets_file.exists():
                with open(self.secrets_file, "rb") as f:
                    self._secrets = tomllib.load(f)
                logger.info(f"Loaded secrets from {self.secrets_file}")
            else:
                logger.warning(f"Secrets file {self.secrets_file} not found. Using environment variables.")
                self._secrets = {}
        except Exception as e:
            logger.error(f"Error loading secrets file: {e}")
            self._secrets = {}
    
    def get(self, key: str, default: Any = None) -> Any:
        """
        Get a secret value by key.
        
        Args:
            key: The key to retrieve (supports dot notation like 'openrouteservice.api_key')
            default: Default value if key not found
            
        Returns:
            The secret value or default
        """
        # First try environment variables (for production)
        env_key = key.upper().replace('.', '_')
        env_value = os.getenv(env_key)
        if env_value is not None:
            return env_value
        
        # Then try secrets file (for local development)
        keys = key.split('.')
        value = self._secrets
        
        try:
            for k in keys:
                value = value[k]
            return value
        except (KeyError, TypeError):
            return default
    
    def get_openrouteservice_key(self) -> Optional[str]:
        """Get the OpenRouteService API key."""
        return self.get('openrouteservice.api_key')
    
    def get_openrouteservice_url(self) -> str:
        """Get the OpenRouteService base URL."""
        return self.get('openrouteservice.base_url', 'https://api.openrouteservice.org/v2')
    
    def get_mapbox_key(self) -> Optional[str]:
        """Get the Mapbox API key."""
        return self.get('mapbox.api_key')
    
    def get_graphhopper_key(self) -> Optional[str]:
        """Get the GraphHopper API key."""
        return self.get('graphhopper.api_key')
    
    def is_debug_mode(self) -> bool:
        """Check if debug mode is enabled."""
        return self.get('development.debug', False)
    
    def get_log_level(self) -> str:
        """Get the log level."""
        return self.get('development.log_level', 'INFO')

# Global secrets manager instance
secrets = SecretsManager()

def get_secret(key: str, default: Any = None) -> Any:
    """
    Convenience function to get a secret value.
    
    Args:
        key: The key to retrieve
        default: Default value if key not found
        
    Returns:
        The secret value or default
    """
    return secrets.get(key, default) 