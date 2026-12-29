import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useStore } from '../../../lib/store/store';
import type { JarvisStatus } from '../store';
import { SummonJarvisButton } from './SummonJarvisButton';

vi.mock('../../../lib/ui/platform', () => ({ isMac: () => true }));

const STATUS: JarvisStatus = {
  supported: true,
  platform: 'darwin',
  installed: false,
  helper_installed: false,
  permissions: {
    platform: 'darwin',
    screen_recording: false,
    accessibility: false,
    input_monitoring: false,
    microphone_available: true,
    all_required_granted: false,
  },
  local_model: { model_id: 'a-model', installed: false, cache_path: '', size_mb: 0 },
};
const INSTALLED = { ...STATUS, installed: true };
const READY = {
  ...INSTALLED,
  permissions: { ...STATUS.permissions, all_required_granted: true },
};

afterEach(cleanup);

it.each([
  ['Summon Jarvis', 'Summon Jarvis', STATUS],
  ['Summon Jarvis, finish setup', 'Jarvisfinish setup', INSTALLED],
  ['Jarvis on watch', 'Jarvison watch', READY],
])('is named "%s" and opens the setup', (name, text, status) => {
  useStore.setState({ dataMode: 'mock', jarvisOpen: false, jarvisStatus: status });
  render(<SummonJarvisButton />);

  const button = screen.getByRole('button', { name });
  expect(button.textContent).toBe(text);
  fireEvent.click(button);

  expect(useStore.getState().jarvisOpen).toBe(true);
});
