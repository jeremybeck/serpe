import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import DiscoverMode from './DiscoverMode';
import { loadRoads } from '../services/api';

vi.mock('../services/api', () => ({ loadRoads: vi.fn() }));

it('loads the current discovery form under React 19 and returns roads to the app', async () => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const container = document.createElement('div');
  document.body.append(container);
  const root = createRoot(container);
  const loaded = vi.fn();
  const complete = vi.fn();
  const result = { place: 'Golden, CO, USA', roads: [{ id: 'lookout' }] };
  loadRoads.mockResolvedValue(result);
  try {
    await act(async () => root.render(<DiscoverMode onRoadsLoaded={loaded} onLoadComplete={complete} />));
    expect(container.querySelector('input[type=text]').value).toBe('Golden, CO, USA');
    await act(async () => container.querySelector('button').click());
    expect(loadRoads).toHaveBeenCalledWith({ place: 'Golden, CO, USA', min_len: 5, min_speed: 20, max_roads: 1000 });
    expect(loaded).toHaveBeenCalledWith(result);
    expect(complete).toHaveBeenCalledOnce();
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});
