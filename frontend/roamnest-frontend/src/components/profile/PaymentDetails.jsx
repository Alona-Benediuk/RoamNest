import { useEffect, useState } from 'react';
import {
    getCards,
    addCard,
    verifyCard,
    setPrimaryCard,
    deleteCard,
} from '../../api/payment';

const maskCard = (number = '') => {
    const digits = String(number).replace(/\D/g, '');
    const last4 = digits.slice(-4) || '0000';
    return `•••• ${last4}`;
};

const PaymentDetails = () => {
    const [cards, setCards] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [busyId, setBusyId] = useState(null);

    const [form, setForm] = useState({
        card_number: '',
        expiry: '',
        holder_name: '',
    });
    const [adding, setAdding] = useState(false);

    const load = async () => {
        setLoading(true);
        setError('');
        try {
            const data = await getCards();
            setCards(data);
        } catch (err) {
            console.error(err);
            setError('Не вдалося завантажити платіжні дані.');
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        load();
    }, []);

    const handleAdd = async (e) => {
        e.preventDefault();
        setError('');

        const digits = form.card_number.replace(/\D/g, '');
        if (digits.length < 12) {
            setError('Введіть коректний номер картки.');
            return;
        }
        if (!form.expiry.trim()) {
            setError('Вкажіть термін дії (MM/YY).');
            return;
        }

        setAdding(true);
        try {
            const created = await addCard(form);
            setForm({ card_number: '', expiry: '', holder_name: '' });
            await load();

            // Сразу предлагаем тестовую верификацию
            if (created?.id) {
                await verifyCard(created.id);
                await load();
            }
        } catch (err) {
            console.error(err?.response?.data || err);
            setError(
                err?.response?.data?.detail ||
                'Не вдалося додати картку. Перевірте дані.'
            );
        } finally {
            setAdding(false);
        }
    };

    const handleVerify = async (id) => {
        setBusyId(id);
        setError('');
        try {
            await verifyCard(id);
            await load();
        } catch (err) {
            console.error(err?.response?.data || err);
            setError('Помилка верифікації картки.');
        } finally {
            setBusyId(null);
        }
    };

    const handlePrimary = async (id) => {
        setBusyId(id);
        setError('');
        try {
            await setPrimaryCard(id);
            await load();
        } catch (err) {
            console.error(err?.response?.data || err);
            setError('Не вдалося змінити основну картку.');
        } finally {
            setBusyId(null);
        }
    };

    const handleDelete = async (id) => {
        if (!window.confirm('Видалити картку?')) return;
        setBusyId(id);
        setError('');
        try {
            await deleteCard(id);
            await load();
        } catch (err) {
            console.error(err?.response?.data || err);
            setError('Не вдалося видалити картку.');
        } finally {
            setBusyId(null);
        }
    };

    return (
        <section className="payment-details">
            <h2>Платіжні дані</h2>
            <p style={{ fontSize: 14, opacity: 0.8 }}>
                Картка використовується для імітації оплати після підтвердження
                бронювання власником. Введення картки тут не списує кошти.
            </p>

            {error && <div style={{ color: 'crimson', margin: '8px 0' }}>{error}</div>}

            {loading ? (
                <div>Завантаження...</div>
            ) : cards.length === 0 ? (
                <p>Немає збережених карток.</p>
            ) : (
                <ul className="cards-list">
                    {cards.map((c) => {
                        const brand = c.brand || c.card_type || 'Card';
                        const last4 = c.last4 || String(c.card_number || '').slice(-4);
                        return (
                            <li key={c.id} className="card-item">
                                <div>
                                    <strong>{brand}</strong> {maskCard(last4)}
                                    {c.is_primary && (
                                        <span className="badge-primary"> Основна</span>
                                    )}
                                    <div>
                                        Статус:{' '}
                                        {c.is_verified ? (
                                            <span style={{ color: 'green' }}>Верифікована</span>
                                        ) : (
                                            <span style={{ color: 'orange' }}>Не верифікована</span>
                                        )}
                                    </div>
                                </div>

                                <div className="card-actions">
                                    {!c.is_verified && (
                                        <button
                                            type="button"
                                            disabled={busyId === c.id}
                                            onClick={() => handleVerify(c.id)}
                                        >
                                            Верифікувати
                                        </button>
                                    )}
                                    {!c.is_primary && (
                                        <button
                                            type="button"
                                            disabled={busyId === c.id || !c.is_verified}
                                            onClick={() => handlePrimary(c.id)}
                                        >
                                            Зробити основною
                                        </button>
                                    )}
                                    <button
                                        type="button"
                                        disabled={busyId === c.id}
                                        onClick={() => handleDelete(c.id)}
                                    >
                                        Видалити
                                    </button>
                                </div>
                            </li>
                        );
                    })}
                </ul>
            )}

            <form onSubmit={handleAdd} className="add-card-form" style={{ marginTop: 16 }}>
                <h3>Додати картку</h3>
                <input
                    type="text"
                    placeholder="Номер картки"
                    value={form.card_number}
                    onChange={(e) =>
                        setForm((p) => ({ ...p, card_number: e.target.value }))
                    }
                />
                <input
                    type="text"
                    placeholder="MM/YY"
                    value={form.expiry}
                    onChange={(e) => setForm((p) => ({ ...p, expiry: e.target.value }))}
                />
                <input
                    type="text"
                    placeholder="Ім'я власника"
                    value={form.holder_name}
                    onChange={(e) =>
                        setForm((p) => ({ ...p, holder_name: e.target.value }))
                    }
                />
                <button type="submit" disabled={adding}>
                    {adding ? 'Додавання...' : 'Додати та верифікувати'}
                </button>
            </form>
        </section>
    );
};

export default PaymentDetails;