import axios from 'axios';

// Configure axios base URL for the Flask API
// Use environment variable for production, fallback to localhost for development
const API_BASE_URL = process.env.REACT_APP_API_URL || 'http://localhost:5050/api';

// Create axios instance with default configuration
const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// API service functions
export const loadRoads = async (place) => {
  try {
    const payload = { place };
    const response = await apiClient.post('/load-roads', payload);
    return response.data;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to load roads');
  }
};

export const getRoadNames = async () => {
  try {
    const response = await apiClient.get('/road-names');
    return response.data.road_names;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to get road names');
  }
};

export const discoverRoads = async (criteria) => {
  try {
    const response = await apiClient.post('/discover-roads', criteria);
    return response.data.roads;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to discover roads');
  }
};

export const getRoadDetails = async (roadName) => {
  try {
    const response = await apiClient.post('/road-details', { road_name: roadName });
    console.log('API response for road details:', response.data);
    return response.data;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to get road details');
  }
};

export const getAllRoads = async () => {
  try {
    const response = await apiClient.get('/all-roads');
    return response.data.roads;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to get all roads');
  }
};

export const getStatus = async () => {
  try {
    const response = await apiClient.get('/status');
    return response.data;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to get status');
  }
};

export const planTrip = async (tripParams) => {
  try {
    const response = await apiClient.post('/plan-trip', tripParams);
    return response.data;
  } catch (error) {
    throw new Error(error.response?.data?.error || 'Failed to plan trip');
  }
}; 