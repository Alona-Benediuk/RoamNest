import { useEffect, useState } from 'react';
import { getOwnerBookings, updateOwnerBooking } from '../../api/bookings';

const STATUS_LABELS = {
    PENDING: 'Очікує підтвердження',
    CONFIRMED: 'Підтверджено',
    CANCELLED: 'Скасовано',
    REJECTED: 'Відхилено',
    COMPLETED: 'Завершено',
    NO_SHOW: 'Не з’явився',
};

const OwnerBookings = () => {
    const [bookings, setBookings] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [busyId, setBusyId] = useState(null);

    const load = async () => {
        setLoading(true);
        setError('');
        try {
            const data = await getOwnerBookings();
            setBookings(data);
        } catch (err) {
            console.error(err);
            setError('Не вдалося завантажити бронювання.');
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        load();
    }, []);

    const replaceBooking = (updated) => {
        if (!updated?.id) return;
        setBookings(prev =>
            prev.map(b => (String(b.id) === String(updated.id) ? { ...b, ...updated } : b))
        );
    };

    const handleAction = async (booking, nextStatus) => {
        setBusyId(booking.id);
        setError('');
        try {
            const updated = await updateOwnerBooking(booking.id, { status: nextStatus });
            replaceBooking(updated);
        } catch (err) {
            const code = err?.response?.status;
            const data = err?.response?.data;

            if (code === 409 && data?.booking) {
                // Бэкенд вернул актуальную бронь (например, CANCELLED при FAILED оплате)
                replaceBooking(data.booking);
                setError(
                    `${data.detail || 'Конфлікт статусу.'}${
                        data.payment_status ? ` (payment: ${data.payment_status})` : ''
                    }`
                );
            } else {
                console.error('Owner PATCH error:', data || err);
                setError(data?.detail || 'Не вдалося оновити бронювання.');
                await load(); // На всякий случай перечитываем список
            }
        } finally {
            setBusyId(null);
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;

    return (
        <div className="owner-bookings">
            <h2>Бронювання</h2>
            {error && <div style={{ color: 'crimson' }}>{error}</div>}

            {bookings.length === 0 ? (
                <p>Бронювань поки немає.</p>
            ) : (
                <div className="bookings-list">
                    {bookings.map(b => (
                        <div key={b.id} className="booking-card">
                            <div><strong>#{b.id}</strong> — {b.property_title}</div>
                            {b.rental_unit_title && <div>Тип: {b.rental_unit_title}</div>}
                            <div>Дати: {b.check_in} — {b.check_out}</div>
                            <div>Гостей: {b.guests}</div>
                            <div>Статус: <strong>{STATUS_LABELS[b.status] || b.status}</strong></div>
                            {b.total_price != null && <div>Сума: ${b.total_price}</div>}

                            {b.status === 'PENDING' && (
                                <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
                                    <button
                                        type="button"
                                        disabled={busyId === b.id}
                                        onClick={() => handleAction(b, 'CONFIRMED')}
                                    >
                                        Підтвердити
                                    </button>
                                    <button
                                        type="button"
                                        disabled={busyId === b.id}
                                        onClick={() => handleAction(b, 'REJECTED')}
                                    >
                                        Відхилити
                                    </button>
                                </div>
                            )}

                            {b.status === 'CONFIRMED' && (
                                <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
                                    <button
                                        type="button"
                                        disabled={busyId === b.id}
                                        onClick={() => handleAction(b, 'CANCELLED')}
                                    >
                                        Скасувати
                                    </button>
                                    <button
                                        type="button"
                                        disabled={busyId === b.id}
                                        onClick={() => handleAction(b, 'COMPLETED')}
                                    >
                                        Завершити
                                    </button>
                                    <button
                                        type="button"
                                        disabled={busyId === b.id}
                                        onClick={() => handleAction(b, 'NO_SHOW')}
                                    >
                                        No-show
                                    </button>
                                </div>
                            )}
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
};

export default OwnerBookings;