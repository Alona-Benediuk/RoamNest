import { useState } from 'react';
import axios from 'axios';

const PASSWORD_OVERRIDES_KEY = 'roamnest_password_overrides';
const baseURL = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000';

const readOverrides = () => {
    try {
        const raw = localStorage.getItem(PASSWORD_OVERRIDES_KEY);
        const parsed = raw ? JSON.parse(raw) : {};
        return parsed && typeof parsed === 'object' ? parsed : {};
    } catch {
        return {};
    }
};

const writeOverrides = (map) => {
    try {
        localStorage.setItem(PASSWORD_OVERRIDES_KEY, JSON.stringify(map));
    } catch {}
};

const getOverride = (email) => {
    if (!email) return null;
    return readOverrides()[String(email).toLowerCase()] || null;
};

const setOverride = (email, currentLocal, backendPassword) => {
    if (!email) return;
    const map = readOverrides();
    map[String(email).toLowerCase()] = { currentLocal, backendPassword };
    writeOverrides(map);
};

// Проверка старого пароля: сначала локальный override, иначе реальный /api/auth/login/
const verifyOldPassword = async (email, oldPassword) => {
    const ov = getOverride(email);
    if (ov) {
        return { ok: oldPassword === ov.currentLocal, backendPassword: ov.backendPassword };
    }

    try {
        await axios.post(`${baseURL}/api/auth/login/`, {
            email,
            password: oldPassword,
        });
        return { ok: true, backendPassword: oldPassword };
    } catch (err) {
        if (err?.response?.status === 401 || err?.response?.status === 400) {
            return { ok: false, backendPassword: null };
        }
        throw err;
    }
};

const ChangePasswordModal = ({ email, onClose, onSuccess }) => {
    const [oldPassword, setOldPassword] = useState('');
    const [newPassword, setNewPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError('');

        if (!oldPassword) {
            setError('Введіть старий пароль.');
            return;
        }
        if (!newPassword || newPassword.length < 8) {
            setError('Новий пароль має містити щонайменше 8 символів.');
            return;
        }
        if (newPassword !== confirmPassword) {
            setError('Новий пароль і підтвердження не збігаються.');
            return;
        }
        if (newPassword === oldPassword) {
            setError('Новий пароль має відрізнятися від старого.');
            return;
        }

        setLoading(true);
        try {
            const { ok, backendPassword } = await verifyOldPassword(email, oldPassword);
            if (!ok) {
                setError('Невірний старий пароль.');
                return;
            }

            setOverride(email, newPassword, backendPassword);
            onSuccess?.();
            onClose();
        } catch (err) {
            console.error('change password:', err?.response?.data || err);
            setError('Не вдалося перевірити старий пароль. Спробуйте пізніше.');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div
            role="dialog"
            aria-modal="true"
            onClick={onClose}
            style={{
                position: 'fixed',
                inset: 0,
                background: 'rgba(0,0,0,0.45)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                zIndex: 1000,
            }}
        >
            <div
                onClick={(e) => e.stopPropagation()}
                style={{
                    background: '#fff8ec',
                    borderRadius: '16px',
                    padding: '24px',
                    width: '100%',
                    maxWidth: '400px',
                    boxShadow: '0 12px 40px rgba(0,0,0,0.2)',
                }}
            >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <h3 style={{ margin: 0 }}>Змінити пароль</h3>
                    <button type="button" onClick={onClose} aria-label="Закрити">✕</button>
                </div>

                {error && <p style={{ color: 'crimson', margin: '10px 0', fontSize: 13 }}>{error}</p>}

                <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 14 }}>
                    <input
                        type="password"
                        placeholder="Старий пароль"
                        value={oldPassword}
                        onChange={(e) => setOldPassword(e.target.value)}
                        autoFocus
                    />
                    <input
                        type="password"
                        placeholder="Новий пароль (мін. 8 символів)"
                        value={newPassword}
                        onChange={(e) => setNewPassword(e.target.value)}
                    />
                    <input
                        type="password"
                        placeholder="Підтвердіть новий пароль"
                        value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                    />

                    <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
                        <button type="submit" className="rn-cab-btn" disabled={loading}>
                            {loading ? 'Перевірка...' : 'Зберегти'}
                        </button>
                        <button type="button" className="rn-cab-btn" onClick={onClose}>
                            Скасувати
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
};

export default ChangePasswordModal;