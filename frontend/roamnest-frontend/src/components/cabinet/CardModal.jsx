import { useEffect, useState } from 'react';
import axiosClient from '../../api/axiosClient';

const OWNER_CARDS_KEY = 'roamnest_owner_cards';

const getLast4 = (m) => {
    if (!m) return '';
    if (m.last4) return String(m.last4);
    const raw = String(m.card_number || m.number || '').replace(/\D/g, '');
    if (raw.length >= 4) return raw.slice(-4);
    const parts = String(m.card_number || '').trim().split(/\s+/);
    const lastPart = parts[parts.length - 1] || '';
    return lastPart.slice(-4);
};

const formatExpiry = (m) => {
    if (!m) return '';
    if (m.expiry) return m.expiry;
    if (m.expiry_month && m.expiry_year) {
        const mm = String(m.expiry_month).padStart(2, '0');
        const yy = String(m.expiry_year).slice(-2);
        return `${mm}/${yy}`;
    }
    return '';
};

const readOwnerCards = () => {
    try {
        const raw = localStorage.getItem(OWNER_CARDS_KEY);
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed : [];
    } catch {
        return [];
    }
};

const writeOwnerCards = (cards) => {
    try {
        localStorage.setItem(OWNER_CARDS_KEY, JSON.stringify(cards));
    } catch {}
};

const CardModal = ({ isOwner = false, onClose, onChanged }) => {
    const [cards, setCards] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [busyId, setBusyId] = useState(null);
    const [adding, setAdding] = useState(false);

    const [form, setForm] = useState({
        card_number: '',
        cardholder_name: '',
        expiry_month: '',
        expiry_year: '',
        cvv: '',
    });

    const loadCards = async () => {
        setLoading(true);
        setError('');
        try {
            if (isOwner) {
                setCards(readOwnerCards());
            } else {
                const { data } = await axiosClient.get('/api/payment-methods/');
                setCards(Array.isArray(data) ? data : data.results || []);
            }
        } catch (err) {
            console.error('load cards:', err);
            setError('Не вдалося завантажити картки.');
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        loadCards();
    }, [isOwner]);

    const handleAdd = async (e) => {
        e.preventDefault();
        setError('');

        const digits = form.card_number.replace(/\D/g, '');
        if (digits.length < 12) {
            setError('Введіть коректний номер картки.');
            return;
        }

        const name = form.cardholder_name.trim();
        if (!name) {
            setError("Вкажіть ім'я власника картки.");
            return;
        }

        const month = Number(form.expiry_month);
        if (!month || month < 1 || month > 12) {
            setError('Вкажіть місяць дії картки (від 1 до 12).');
            return;
        }

        let year = Number(form.expiry_year);
        if (String(form.expiry_year).trim().length === 2) {
            year += 2000;
        }
        const currentYear = new Date().getFullYear();
        if (!year || year < currentYear || year > 2100) {
            setError(`Вкажіть коректний рік (наприклад, ${currentYear + 2}).`);
            return;
        }

        const cvv = form.cvv.trim();
        if (!/^\d{3,4}$/.test(cvv)) {
            setError('CVV має містити 3 або 4 цифри.');
            return;
        }

        setAdding(true);
        try {
            if (isOwner) {
                const current = readOwnerCards();
                const hasDefault = current.some((c) => c.is_default);
                const newCard = {
                    id: `owner-card-${Date.now()}`,
                    brand: 'Card',
                    last4: digits.slice(-4),
                    cardholder_name: name,
                    expiry: `${String(month).padStart(2, '0')}/${String(year).slice(-2)}`,
                    expiry_month: month,
                    expiry_year: year,
                    is_default: !hasDefault,
                    is_verified: true,
                    status: 'VERIFIED',
                };
                const next = [...current, newCard];
                writeOwnerCards(next);
                setCards(next);
            } else {
                await axiosClient.post('/api/payment-methods/', {
                    card_number: digits,
                    cardholder_name: name,
                    expiry_month: month,
                    expiry_year: year,
                    cvv,
                });
                await loadCards();
            }

            setForm({
                card_number: '',
                cardholder_name: '',
                expiry_month: '',
                expiry_year: '',
                cvv: '',
            });
            onChanged?.();
        } catch (err) {
            console.error('add card:', err?.response?.data || err);
            const data = err?.response?.data;
            setError(
                data?.detail ||
                (typeof data === 'string' ? data : JSON.stringify(data)) ||
                'Не вдалося додати картку.'
            );
        } finally {
            setAdding(false);
        }
    };

    const handleSetDefault = async (id) => {
        setBusyId(id);
        setError('');
        try {
            if (isOwner) {
                const current = readOwnerCards();
                const next = current.map((c) => ({ ...c, is_default: c.id === id }));
                writeOwnerCards(next);
                setCards(next);
            } else {
                await axiosClient.post(`/api/payment-methods/${id}/set-default/`);
                await loadCards();
            }
            onChanged?.();
        } catch (err) {
            console.error('set-default:', err?.response?.data || err);
            setError('Не вдалося зробити картку основною.');
        } finally {
            setBusyId(null);
        }
    };

    const handleDelete = async (id) => {
        if (!window.confirm('Видалити картку?')) return;
        setBusyId(id);
        setError('');
        try {
            if (isOwner) {
                const current = readOwnerCards();
                let next = current.filter((c) => c.id !== id);
                if (next.length > 0 && !next.some((c) => c.is_default)) {
                    next = next.map((c, idx) => ({ ...c, is_default: idx === 0 }));
                }
                writeOwnerCards(next);
                setCards(next);
            } else {
                await axiosClient.delete(`/api/payment-methods/${id}/`);
                await loadCards();
            }
            onChanged?.();
        } catch (err) {
            console.error('delete card:', err?.response?.data || err);
            setError('Не вдалося видалити картку.');
        } finally {
            setBusyId(null);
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
                    maxWidth: '440px',
                    maxHeight: '85vh',
                    overflowY: 'auto',
                    boxShadow: '0 12px 40px rgba(0,0,0,0.2)',
                }}
            >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <h3 style={{ margin: 0 }}>Платіжні дані</h3>
                    <button type="button" onClick={onClose} aria-label="Закрити">✕</button>
                </div>

                {error && <p style={{ color: 'crimson', margin: '10px 0', fontSize: 13 }}>{error}</p>}

                <div style={{ marginTop: 16 }}>
                    {loading ? (
                        <p>Завантаження...</p>
                    ) : cards.length === 0 ? (
                        <p style={{ opacity: 0.8 }}>Немає збережених карток.</p>
                    ) : (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                            {cards.map((m) => {
                                const brand = m.brand || m.card_type || m.payment_system || 'Card';
                                const last4 = getLast4(m);
                                const isDefault = Boolean(m.is_default || m.is_primary);
                                const status = String(m.status || (m.is_verified ? 'VERIFIED' : '')).toUpperCase();
                                const isVerified = status === 'VERIFIED' || Boolean(m.is_verified);
                                const exp = formatExpiry(m);

                                return (
                                    <div
                                        key={m.id}
                                        style={{
                                            display: 'flex',
                                            justifyContent: 'space-between',
                                            alignItems: 'center',
                                            gap: 10,
                                            padding: '10px 12px',
                                            border: '1px solid #e5dccb',
                                            borderRadius: 10,
                                            background: '#fffdf8',
                                        }}
                                    >
                                        <div>
                                            <strong>{brand}</strong>{' '}
                                            {last4 ? `•••• ${last4}` : '•••• ••••'}
                                            {isDefault && (
                                                <span
                                                    style={{
                                                        marginLeft: 6,
                                                        fontSize: 11,
                                                        padding: '2px 6px',
                                                        borderRadius: 999,
                                                        background: '#f5b942',
                                                        fontWeight: 600,
                                                    }}
                                                >
                                                    Основна
                                                </span>
                                            )}
                                            <div style={{ fontSize: 12, opacity: 0.75 }}>
                                                {isVerified ? 'Верифікована' : 'Не верифікована'}
                                                {exp ? ` · до ${exp}` : ''}
                                            </div>
                                        </div>

                                        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                                            {!isDefault && (
                                                <button
                                                    type="button"
                                                    className="rn-cab-btn"
                                                    style={{ padding: '4px 10px', fontSize: '12px' }}
                                                    disabled={busyId === m.id}
                                                    onClick={() => handleSetDefault(m.id)}
                                                >
                                                    Основна
                                                </button>
                                            )}
                                            <button
                                                type="button"
                                                className="rn-cab-btn"
                                                style={{ padding: '4px 10px', fontSize: '12px' }}
                                                disabled={busyId === m.id}
                                                onClick={() => handleDelete(m.id)}
                                            >
                                                Видалити
                                            </button>
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                    )}
                </div>

                <form onSubmit={handleAdd} style={{ marginTop: '20px', display: 'flex', flexDirection: 'column', gap: '8px' }}>
                    <h4 style={{ margin: '0 0 4px' }}>Додати картку</h4>

                    <input
                        type="text"
                        placeholder="Номер картки (напр. 4111 1111 1111 1111)"
                        value={form.card_number}
                        onChange={(e) => setForm((p) => ({ ...p, card_number: e.target.value }))}
                    />

                    <input
                        type="text"
                        placeholder="Ім'я власника (латиницею)"
                        value={form.cardholder_name}
                        onChange={(e) => setForm((p) => ({ ...p, cardholder_name: e.target.value }))}
                    />

                    <div style={{ display: 'flex', gap: '8px' }}>
                        <input
                            type="number"
                            min="1"
                            max="12"
                            placeholder="Місяць (MM)"
                            value={form.expiry_month}
                            onChange={(e) => setForm((p) => ({ ...p, expiry_month: e.target.value }))}
                            style={{ flex: 1 }}
                        />
                        <input
                            type="number"
                            placeholder="Рік (YYYY)"
                            value={form.expiry_year}
                            onChange={(e) => setForm((p) => ({ ...p, expiry_year: e.target.value }))}
                            style={{ flex: 1 }}
                        />
                    </div>

                    <input
                        type="text"
                        placeholder="CVV"
                        maxLength={4}
                        value={form.cvv}
                        onChange={(e) => setForm((p) => ({ ...p, cvv: e.target.value }))}
                    />

                    <div style={{ display: 'flex', gap: '8px', marginTop: '4px' }}>
                        <button type="submit" className="rn-cab-btn" disabled={adding}>
                            {adding ? 'Додавання...' : 'Зберегти'}
                        </button>
                        <button type="button" className="rn-cab-btn" onClick={onClose}>
                            Закрити
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
};

export default CardModal;