export interface TelegramUser {
  id: number;
  username?: string;
  first_name?: string;
  last_name?: string;
}

export interface Player {
  telegram_user_id: number;
  username?: string;
  display_name: string;
  is_ready: boolean;
}

export interface Room {
  code: string;
  status: 'waiting' | 'ready_to_start' | 'in_progress';
  players: Player[];
  can_start: boolean;
}

export interface RoomsResponse {
  rooms: Room[];
}
