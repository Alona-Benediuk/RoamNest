import { useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { getPropertyById } from '../api/properties';
import { createBooking } from '../api/bookings';
import { getCards } from '../api/payment';
import axiosClient from '../api/axiosClient';

const STATUS_LABELS = {
    PENDING: 'Очікує підтвердження власником',
    CONFIRMED: 'Підтверджено власником',
    CANCELLED: 'Скасовано',
    REJECTED: 'Відхилено',
};

const formatDate = (iso) => {
    if (!iso) return '—';
    const [y, m, d] = iso.split('-');
    return `${d}.${m}.${y}`;
};

const BookingCheckout = () => {
    const params = useParams();
    const navigate = useNavigate();
    const location = useLocation();
    const state = location.state || {};

    // ID жилья: из URL (/checkout/:id, /booking/:id) или из state
    const propertyId =
        params.id ||
        params.propertyId ||
        state.propertyId ||
        state.property_id ||
        state.property?.id ||
        null;

    const [checkIn, setCheckIn] = useState(state.check_in || '');
    const [checkOut, setCheckOut] = useState(state.check_out || '');
    const [guests, setGuests] = useState(state.guests || 2);
    const [rentalUnitId, setRentalUnitId] = useState(
        state.rental_unit_id || state.rentalUnitId || state.rental_unit || null
    );

    const [property, setProperty] = useState(null);
    const [cards, setCards] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [bookingResult, setBookingResult] = useState(null);

    const [contact, setContact] = useState({
        contact_name: '',
        contact_phone: '',
        contact_email: '',
        special_requests: '',
    });

    useEffect(() => {
        if (!propertyId) {
            setLoading(false);
            setError('Не вказано ID житла. Поверніться до картки житла та натисніть «Забронювати».');
            return;
        }

        const load = async () => {
            setLoading(true);
            setError('');
            try {
                const [prop, userCards, profile] = await Promise.all([
                    getPropertyById(propertyId),
                    getCards().catch(() => []),
                    axiosClient.get('/api/profile/').then((r) => r.data).catch(() => null),
                ]);

                setProperty(prop);
                setCards(userCards);

                if (!rentalUnitId && prop?.rental_units?.length) {
                    setRentalUnitId(prop.rental_units[0].id);
                }

                if (profile) {
                    setContact((prev) => ({
                        ...prev,
                        contact_name:
                            prev.contact_name ||
                            `${profile.first_name || ''} ${profile.last_name || ''}`.trim(),
                        contact_phone: prev.contact_phone || profile.phone || '',
                        contact_email: prev.contact_email || profile.email || '',
                    }));
                }
            } catch (err) {
                console.error('load checkout:', err?.response?.data || err);
                setError('Не вдалося завантажити дані для бронювання.');
            } finally {
                setLoading(false);
            }
        };

        load();
    }, [propertyId, rentalUnitId]);

    // Основная карта: бэкенд использует is_default и status/is_verified
    const primaryCard = useMemo(
        () =>
            cards.find((c) => {
                const isDefault = Boolean(c.is_default || c.is_primary);
                const status = String(c.status || '').toUpperCase();
                const isVerified = status === 'VERIFIED' || Boolean(c.is_verified);
                return isDefault && isVerified;
            }),
        [cards]
    );

    const nights = useMemo(() => {
        if (!checkIn || !checkOut) return 0;
        const diff = (new Date(checkOut) - new Date(checkIn)) / 86400000;
        return diff > 0 ? Math.round(diff) : 0;
    }, [checkIn, checkOut]);

    const unit = useMemo(() => {
        if (!property) return null;
        const units = property.rental_units || [];
        if (rentalUnitId) {
            return units.find((u) => String(u.id) === String(rentalUnitId)) || units[0] || null;
        }
        return units[0] || null;
    }, [property, rentalUnitId]);

    const pricePerNight = Number(unit?.price_per_night ?? 0);
    const estimatedTotal = nights > 0 ? pricePerNight * nights : 0;

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError('');

        if (!unit?.id) {
            setError('Не вибрано тип розміщення.');
            return;
        }
        if (!checkIn || !checkOut || nights <= 0) {
            setError('Оберіть коректні дати заїзду та виїзду.');
            return;
        }
        if (!contact.contact_name.trim() || !contact.contact_phone.trim() || !contact.contact_email.trim()) {
            setError('Заповніть контактні дані.');
            return;
        }
        if (!primaryCard) {
            setError('Немає основної верифікованої картки. Додайте її в кабінеті.');
            return;
        }

        setSubmitting(true);
        try {
            const payload = {
                rental_unit: Number(unit.id),
                check_in: checkIn,
                check_out: checkOut,
                guests: Number(guests) || 1,
                contact_name: contact.contact_name.trim(),
                contact_phone: contact.contact_phone.trim(),
                contact_email: contact.contact_email.trim(),
                special_requests: contact.special_requests.trim(),
            };

            const created = await createBooking(payload);
            setBookingResult(created);
        } catch (err) {
            console.error('Booking error:', err?.response?.data || err);
            const data = err?.response?.data;
            setError(
                data?.detail ||
                (typeof data === 'string' ? data : JSON.stringify(data)) ||
                'Не вдалося створити бронювання.'
            );
        } finally {
            setSubmitting(false);
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;

    if (bookingResult) {
        const status = bookingResult.status || 'PENDING';
        const total = Number(bookingResult.total_price ?? estimatedTotal);

        return (
            <div className="checkout-page">
                <div className="container" style={{ maxWidth: 600, margin: '40px auto' }}>
                    <h2>Запит на бронювання створено</h2>
                    <p>Очікує підтвердження власника.</p>

                    <div className="summary-box" style={{ marginTop: 16 }}>
                        <p><strong>ID:</strong> #{bookingResult.id}</p>
                        <p><strong>Статус:</strong> {STATUS_LABELS[status] || status}</p>
                        <p><strong>Об'єкт:</strong> {bookingResult.property_title || property?.title}</p>
                        <p><strong>Дати:</strong> {formatDate(checkIn)} — {formatDate(checkOut)}</p>
                        <p><strong>Гостей:</strong> {guests}</p>
                        <p><strong>Ціна за ніч:</strong> ${bookingResult.price_per_night ?? pricePerNight}</p>
                        <p><strong>Разом (total_price):</strong> ${total}</p>
                        <p style={{ fontSize: 13, opacity: 0.75 }}>
                            Оплата ще не проведена. Mock-списання відбудеться після підтвердження власником.
                        </p>
                    </div>

                    <div style={{ display: 'flex', gap: 12, marginTop: 20 }}>
                        <button onClick={() => navigate('/profile')}>До кабінету</button>
                        <button onClick={() => navigate('/search')}>До пошуку</button>
                    </div>
                </div>
            </div>
        );
    }

    if (!propertyId) {
        return (
            <div className="checkout-page">
                <div className="container" style={{ maxWidth: 600, margin: '40px auto' }}>
                    <p style={{ color: 'crimson' }}>{error}</p>
                    <button onClick={() => navigate('/search')}>До пошуку</button>
                </div>
            </div>
        );
    }

    return (
        <div className="checkout-page">
            <div className="container" style={{ maxWidth: 700, margin: '40px auto' }}>
                <h1>Підтвердження бронювання</h1>

                <div className="booking-summary">
                    <h2>{property?.title}</h2>
                    <p>{property?.city}, {property?.country}</p>

                    <div style={{ display: 'flex', gap: 12, marginTop: 8, flexWrap: 'wrap' }}>
                        <label>
                            Заїзд:{' '}
                            <input
                                type="date"
                                value={checkIn}
                                onChange={(e) => setCheckIn(e.target.value)}
                            />
                        </label>
                        <label>
                            Виїзд:{' '}
                            <input
                                type="date"
                                value={checkOut}
                                min={checkIn || undefined}
                                onChange={(e) => setCheckOut(e.target.value)}
                            />
                        </label>
                        <label>
                            Гостей:{' '}
                            <input
                                type="number"
                                min="1"
                                value={guests}
                                onChange={(e) => setGuests(e.target.value)}
                            />
                        </label>
                    </div>

                    {(property?.rental_units?.length || 0) > 1 && (
                        <div style={{ marginTop: 8 }}>
                            <label>
                                Тип розміщення:{' '}
                                <select
                                    value={rentalUnitId || ''}
                                    onChange={(e) => setRentalUnitId(e.target.value)}
                                >
                                    {property.rental_units.map((u) => (
                                        <option key={u.id} value={u.id}>
                                            {u.title} — ${u.price_per_night}/ніч
                                        </option>
                                    ))}
                                </select>
                            </label>
                        </div>
                    )}

                    <p style={{ marginTop: 8 }}>
                        {formatDate(checkIn)} — {formatDate(checkOut)} ({nights} ніч.)
                    </p>
                    {unit?.title && <p>Тип розміщення: {unit.title}</p>}
                </div>

                <div className="price-breakdown">
                    <h3>Вартість</h3>
                    <p>
                        ${pricePerNight} × {nights} ніч. = <strong>${estimatedTotal}</strong>
                    </p>
                    <p style={{ fontSize: 13, opacity: 0.8 }}>
                        Без податку. Підсумкове значення буде взято з поля total_price відповіді POST /api/bookings/.
                    </p>
                </div>

                <div className="contact-fields" style={{ marginTop: 16, display: 'flex', flexDirection: 'column', gap: 8 }}>
                    <h3>Контактні дані</h3>
                    <input
                        placeholder="Ім'я"
                        value={contact.contact_name}
                        onChange={(e) => setContact((p) => ({ ...p, contact_name: e.target.value }))}
                    />
                    <input
                        placeholder="Телефон"
                        value={contact.contact_phone}
                        onChange={(e) => setContact((p) => ({ ...p, contact_phone: e.target.value }))}
                    />
                    <input
                        placeholder="Email"
                        type="email"
                        value={contact.contact_email}
                        onChange={(e) => setContact((p) => ({ ...p, contact_email: e.target.value }))}
                    />
                    <textarea
                        placeholder="Побажання (необов'язково)"
                        value={contact.special_requests}
                        onChange={(e) => setContact((p) => ({ ...p, special_requests: e.target.value }))}
                    />
                </div>

                <div className="payment-method-block" style={{ marginTop: 20 }}>
                    <h3>Спосіб оплати</h3>
                    {primaryCard ? (
                        <div>
                            <p>
                                Основна верифікована картка:{' '}
                                <strong>
                                    {primaryCard.brand || primaryCard.card_type || 'Card'}{' '}
                                    •••• {primaryCard.last4 || String(primaryCard.card_number || '').slice(-4)}
                                </strong>
                            </p>
                        </div>
                    ) : (
                        <div style={{ color: '#b45309' }}>
                            <p>У вас немає основної картки зі статусом VERIFIED.</p>
                            <button type="button" onClick={() => navigate('/profile')}>
                                Перейти до платіжних даних
                            </button>
                        </div>
                    )}
                </div>

                {error && <div style={{ color: 'crimson', marginTop: 12 }}>{error}</div>}

                <button
                    type="button"
                    className="owner-save-btn"
                    disabled={submitting || !primaryCard || !unit?.id || nights <= 0}
                    onClick={handleSubmit}
                    style={{ marginTop: 24 }}
                >
                    {submitting ? 'Створення заявки...' : 'Надіслати запит на бронювання'}
                </button>
            </div>
        </div>
    );
};

export default BookingCheckout;