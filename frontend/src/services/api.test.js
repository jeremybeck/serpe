import { afterEach, describe, expect, it, vi } from 'vitest';
import axios from 'axios';

afterEach(() => vi.resetModules());

describe('API configuration and existing request contract', () => {
  for (const configured of ['', 'https://serpe-api.onrender.com/api', '/api']) {
    it(`uses ${configured || 'the localhost fallback'} without changing payloads`, async () => {
      vi.stubEnv('VITE_API_URL', configured);
      const client = axios.create();
      const post = vi.spyOn(client, 'post').mockResolvedValue({ data: { roads: [] } });
      const create = vi.spyOn(axios, 'create').mockReturnValue(client);
      const { loadRoads, getRoadDetails } = await import('./api');
      await loadRoads({ place: 'Golden, CO, USA' });
      expect(create).toHaveBeenCalledWith(expect.objectContaining({
        baseURL: configured || 'http://localhost:5050/api',
      }));
      expect(post).toHaveBeenCalledWith('/load-roads', {
        place: 'Golden, CO, USA', min_len: 0, min_speed: 0, max_roads: 1000,
      });
      await getRoadDetails({ id: 'road-id', road_name: 'Lookout Mountain Road' });
      expect(post).toHaveBeenLastCalledWith('/road-details', {
        road_id: 'road-id', road_name: 'Lookout Mountain Road',
      });
    });
  }

  it('retains meaningful server errors after the environment migration', async () => {
    const client = axios.create();
    vi.spyOn(client, 'post').mockRejectedValue({ response: { data: { error: 'Place not found' } } });
    vi.spyOn(axios, 'create').mockReturnValue(client);
    const { loadRoads } = await import('./api');
    await expect(loadRoads({ place: 'unknown' })).rejects.toThrow('Place not found');
  });
});
