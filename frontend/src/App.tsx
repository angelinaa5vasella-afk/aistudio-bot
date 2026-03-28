import { useEffect, useMemo, useState } from 'react';

import { ApiClient } from './api/client';
import { RoomCard } from './components/RoomCard';
import { getTelegramUser, initTelegramWebApp } from './telegram';
import type { Room } from './types';

type Screen = 'welcome' | 'lobby' | 'table';

function App() {
  const user = useMemo(() => getTelegramUser(), []);
  const [screen, setScreen] = useState<Screen>('welcome');
  const [rooms, setRooms] = useState<Room[]>([]);
  const [currentRoom, setCurrentRoom] = useState<Room | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    initTelegramWebApp();
  }, []);

  const loadRooms = async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await ApiClient.listRooms();
      setRooms(result.rooms);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const goToLobby = async () => {
    setScreen('lobby');
    await loadRooms();
  };

  const createRoom = async () => {
    setLoading(true);
    setError(null);
    try {
      const room = await ApiClient.createRoom(user);
      setCurrentRoom(room);
      setScreen('table');
      await loadRooms();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const joinRoom = async (code: string) => {
    setLoading(true);
    setError(null);
    try {
      const room = await ApiClient.joinRoom(code, user);
      setCurrentRoom(room);
      setScreen('table');
      await loadRooms();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const refreshCurrentRoom = async () => {
    if (!currentRoom) return;
    try {
      const room = await ApiClient.getRoom(currentRoom.code);
      setCurrentRoom(room);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  useEffect(() => {
    if (screen !== 'table' || !currentRoom) return;
    const id = setInterval(refreshCurrentRoom, 3000);
    return () => clearInterval(id);
  }, [screen, currentRoom]);

  const toggleReady = async () => {
    if (!currentRoom) return;
    const me = currentRoom.players.find((p) => p.telegram_user_id === user.id);
    const nextReady = !me?.is_ready;
    try {
      const room = await ApiClient.setReady(currentRoom.code, user, nextReady);
      setCurrentRoom(room);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const startGame = async () => {
    if (!currentRoom) return;
    try {
      const room = await ApiClient.startRoom(currentRoom.code, user);
      setCurrentRoom(room);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <main className="app">
      <header className="header">
        <h1>Poker Duo</h1>
        <p className="muted">Telegram Mini App MVP</p>
      </header>

      {error && <div className="alert">{error}</div>}

      {screen === 'welcome' && (
        <section className="card center">
          <h2>Добро пожаловать за покерный стол</h2>
          <p className="muted">Минималистичный лобби‑режим для игры 1v1 внутри Telegram.</p>
          <button className="btn btn-primary" onClick={goToLobby}>
            Играть
          </button>
        </section>
      )}

      {screen === 'lobby' && (
        <section className="stack">
          <div className="row">
            <h2>Лобби</h2>
            <button className="btn" onClick={loadRooms} disabled={loading}>
              Обновить
            </button>
          </div>

          <button className="btn btn-primary" onClick={createRoom} disabled={loading}>
            Создать стол
          </button>

          <div className="stack">
            {rooms.length === 0 && !loading && <p className="muted">Столы пока не созданы.</p>}
            {rooms.map((room) => (
              <RoomCard key={room.code} room={room} onJoin={joinRoom} />
            ))}
          </div>
        </section>
      )}

      {screen === 'table' && currentRoom && (
        <section className="stack">
          <div className="row">
            <h2>Стол #{currentRoom.code}</h2>
            <button className="btn" onClick={refreshCurrentRoom}>
              Обновить
            </button>
          </div>

          <article className="card">
            <h3>Игроки</h3>
            <ul className="players">
              {currentRoom.players.map((player) => (
                <li key={player.telegram_user_id}>
                  <span>{player.display_name}</span>
                  <span className={player.is_ready ? 'status ready' : 'status wait'}>
                    {player.is_ready ? 'Готов' : 'Не готов'}
                  </span>
                </li>
              ))}
            </ul>
            {currentRoom.players.length < 2 && (
              <p className="muted">Ожидание второго игрока...</p>
            )}
          </article>

          <div className="row">
            <button className="btn" onClick={toggleReady}>
              Готов / Не готов
            </button>
            <button
              className="btn btn-primary"
              onClick={startGame}
              disabled={!currentRoom.can_start || currentRoom.status === 'in_progress'}
            >
              Начать
            </button>
          </div>

          {currentRoom.status === 'in_progress' && (
            <div className="card center">
              <p>Игра помечена как начатая. Полная покерная логика будет добавлена позже.</p>
            </div>
          )}

          <button
            className="btn"
            onClick={() => {
              setCurrentRoom(null);
              setScreen('lobby');
              loadRooms();
            }}
          >
            Назад в лобби
          </button>
        </section>
      )}
    </main>
  );
}

export default App;
