import type { Room } from '../types';

interface RoomCardProps {
  room: Room;
  onJoin: (code: string) => void;
}

export function RoomCard({ room, onJoin }: RoomCardProps) {
  return (
    <article className="card">
      <div className="row">
        <h3>Стол #{room.code}</h3>
        <span className="badge">{room.players.length}/2</span>
      </div>
      <p className="muted">Статус: {room.status === 'waiting' ? 'Ожидание игрока' : room.status === 'ready_to_start' ? 'Готов к старту' : 'Игра началась'}</p>
      <button
        className="btn"
        onClick={() => onJoin(room.code)}
        disabled={room.players.length >= 2 || room.status === 'in_progress'}
      >
        Присоединиться
      </button>
    </article>
  );
}
