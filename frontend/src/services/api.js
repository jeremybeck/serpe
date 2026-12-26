import axios from 'axios';

// Configure axios base URL for the Flask API
// Use environment variable for production, fallback to localhost for development
const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:5050/api';

// Create axios instance with default configuration
const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Capability failure preserves Load Roads while the section dataset rolls out.
export const getCoverage = async signal =>
  (await apiClient.get('/coverage', { signal, timeout: 5000 })).data;
export const getViewportRoads = async (params, signal) =>
  (await apiClient.get('/roads', { params, signal, timeout: 15000 })).data;
export const searchRoadsAndPlaces = async (q, signal) =>
  (await apiClient.get('/search', { params: { q }, signal, timeout: 15000 })).data;
// A stale id answers 404 with an optional nearest same-name hint (A1); that is a result, not an error.
export const getRoadDetail = async ({ id, name, center }, signal) => {
  const params = {};
  if (name && center) { params.name = name; params.center = center.join(','); }
  const response = await apiClient.get(`/roads/${encodeURIComponent(id)}`, { params, signal, timeout: 15000,
    validateStatus: status => status === 200 || status === 404 });
  return response.status === 404 ? { missing: true, ...response.data } : { road: response.data };
};

// API service functions
export const loadRoads = async ({ place, min_len = 0, min_speed = 0, max_roads = 1000 }) => {
  try {
    const payload = { place, min_len, min_speed, max_roads };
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

export const getRoadDetails = async (road) => {
  try {
    const payload = typeof road === 'string'
      ? { road_name: road }
      : { road_id: road.id, road_name: road.road_name };
    const response = await apiClient.post('/road-details', payload);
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
