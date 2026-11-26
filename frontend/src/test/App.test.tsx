import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAuthToken } from '../api/client';
import App from '../App';

describe('AI Content Localization & Translation Manager starter workspace', () => {
  afterEach(() => {
    setAuthToken(null);
    vi.unstubAllGlobals();
  });

  it('renders planned capabilities, AuthGate, and live API health status', async () => {
    const mockFetch = vi.fn().mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === '/api/v1/health') {
        return {
          ok: true,
          status: 200,
          json: async () => ({
            status: 'ok',
            service: 'ai-localization-manager',
            app_name: 'AI Content Localization & Translation Manager',
            version: '0.1.0',
            environment: 'test',
            llm_provider: 'mock',
          }),
        };
      }
      if (url === '/api/v1/auth/demo-accounts') {
        return {
          ok: true,
          status: 200,
          json: async () => [
            {
              email: 'linguist@l10n.local',
              full_name: 'Elena Vance',
              role: 'linguist',
              default_password: 'ChangeMe123!',
            },
          ],
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => [],
      };
    });
    vi.stubGlobal('fetch', mockFetch);

    render(<App />);

    expect(
      screen.getByRole('heading', { name: 'AI Content Localization & Translation Manager' }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/API Healthy \(mock\)/i)).toBeInTheDocument();
    });
    expect(mockFetch).toHaveBeenCalledWith('/api/v1/health');
    expect(screen.getByText('Multi-Locale Asset Sync')).toBeInTheDocument();
    expect(screen.getByText('Elena Vance')).toBeInTheDocument();
  });

  it('shows offline starter preview when health check fails', async () => {
    const mockFetch = vi.fn().mockRejectedValue(new Error('Network down'));
    vi.stubGlobal('fetch', mockFetch);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/Offline Starter Preview/i)).toBeInTheDocument();
    });
    expect(screen.getByText('Translation Memory QA')).toBeInTheDocument();
  });
});
