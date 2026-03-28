import type { TelegramUser } from './types';

declare global {
  interface Window {
    Telegram?: {
      WebApp?: {
        ready: () => void;
        expand: () => void;
        colorScheme: 'light' | 'dark';
        initDataUnsafe?: {
          user?: TelegramUser;
        };
      };
    };
  }
}

export function initTelegramWebApp() {
  const webApp = window.Telegram?.WebApp;
  if (!webApp) {
    return null;
  }

  webApp.ready();
  webApp.expand();
  return webApp;
}

export function getTelegramUser(): TelegramUser {
  const fallback = {
    id: 100001,
    username: 'local_player',
    first_name: 'Local',
    last_name: 'Tester'
  };

  return window.Telegram?.WebApp?.initDataUnsafe?.user ?? fallback;
}

export function formatDisplayName(user: TelegramUser): string {
  const fullName = `${user.first_name ?? ''} ${user.last_name ?? ''}`.trim();
  return fullName || user.username || `Player ${user.id}`;
}
