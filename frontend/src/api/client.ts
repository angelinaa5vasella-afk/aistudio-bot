import type { Room, RoomsResponse, TelegramUser } from '../types';
import { formatDisplayName } from '../telegram';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000';

function userPayload(user: TelegramUser) {
  return {
    telegram_user_id: user.id,
    username: user.username,
    display_name: formatDisplayName(user)
  };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      'Content-Type': 'application/json'
    },
    ...init
  });

  if (!response.ok) {
    const errorBody = await response.json().catch(() => ({ detail: 'Server error' }));
    throw new Error(errorBody.detail ?? 'Server error');
  }

  return response.json() as Promise<T>;
}

export const ApiClient = {
  listRooms: () => request<RoomsResponse>('/rooms'),
  createRoom: (user: TelegramUser) =>
    request<Room>('/rooms', {
      method: 'POST',
      body: JSON.stringify(userPayload(user))
    }),
  joinRoom: (code: string, user: TelegramUser) =>
    request<Room>(`/rooms/${code}/join`, {
      method: 'POST',
      body: JSON.stringify(userPayload(user))
    }),
  getRoom: (code: string) => request<Room>(`/rooms/${code}`),
  setReady: (code: string, user: TelegramUser, ready: boolean) =>
    request<Room>(`/rooms/${code}/ready`, {
      method: 'POST',
      body: JSON.stringify({ ...userPayload(user), ready })
    }),
  startRoom: (code: string, user: TelegramUser) =>
    request<Room>(`/rooms/${code}/start`, {
      method: 'POST',
      body: JSON.stringify(userPayload(user))
    })
};
