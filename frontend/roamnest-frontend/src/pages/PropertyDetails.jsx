import { useParams, useNavigate } from 'react-router-dom';
import { useEffect, useState } from 'react';
import { getPropertyById } from '../api/properties';
import { getPropertyReviews } from '../api/reviews';
import { useAuth } from '../hooks/useAuth';
import { useFavorites } from '../hooks/useFavorites';

const getTodayISO = () => {
    const d = new Date();
    const tzOffset = d.getTimezoneOffset() * 60000;
    return new Date(d.getTime() - tzOffset).toISOString().split('T')[0];
};

const PropertyDetails = () => {
    const { id } = useParams();
    const { user } = useAuth();
    const navigate = useNavigate();

    const { isFavorite, toggleFavorite } = useFavorites();
    const isFav = isFavorite(id);

    const today = getTodayISO();

    const [property, setProperty] = useState(null);
    const [reviews, setReviews] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');

    // Состояния формы бронирования
    const [selectedUnit, setSelectedUnit] = useState(null);
    const [checkIn, setCheckIn] = useState('');
    const [checkOut, setCheckOut] = useState('');
    const [guests, setGuests] = useState(2);

    useEffect(() => {
        const loadData = async () => {
            try {
                const [propertyData, reviewsData] = await Promise.all([
                    getPropertyById(id),
                    getPropertyReviews(id).catch(() => []),
                ]);

                setProperty(propertyData);
                setReviews(
                    Array.isArray(reviewsData)
                        ? reviewsData
                        : reviewsData.results || []
                );

                if (propertyData.rental_units && propertyData.rental_units.length > 0) {
                    setSelectedUnit(propertyData.rental_units[0]);
                }
            } catch (err) {
                console.error(err);
                setError('Не вдалося завантажити інформацію.');
            } finally {
                setLoading(false);
            }
        };

        loadData();
    }, [id]);

    const handleToggleFavorite = async () => {
        if (!user) {
            navigate('/register');
            return;
        }
        await toggleFavorite(id, property);
    };

    const handleCheckInChange = (value) => {
        setCheckIn(value);
        if (checkOut && value && checkOut <= value) {
            setCheckOut('');
        }
    };

    const handleSelectUnit = (unit) => {
        setSelectedUnit(unit);
        // Для не-хостелів кількість гостей не може перевищувати max_guests
        if (property?.property_type !== 'HOSTEL' && unit?.max_guests) {
            setGuests((prev) => Math.min(Math.max(1, Number(prev) || 1), unit.max_guests));
        }
        window.scrollTo({ top: 0, behavior: 'smooth' });
    };

    const handleProceedToCheckout = (e) => {
        e.preventDefault();

        if (!user) {
            navigate('/register');
            return;
        }

        // Контракт 7.2: POST /api/bookings/ доступний лише ролі USER
        if (user.role && String(user.role).toUpperCase() !== 'USER') {
            alert('Бронювання доступне лише для гостей (роль USER).');
            return;
        }

        if (!selectedUnit) {
            alert('Будь ласка, оберіть номер.');
            return;
        }

        if (!checkIn || !checkOut) {
            alert('Оберіть дати заїзду та виїзду.');
            return;
        }

        if (checkIn < today) {
            alert('Дата заїзду не може бути в минулому.');
            return;
        }

        if (checkOut <= checkIn) {
            alert('Дата виїзду має бути пізніше дати заїзду.');
            return;
        }

        const guestCount = Number(guests) || 1;
        if (guestCount < 1) {
            alert('Кількість гостей має бути не менше 1.');
            return;
        }

        if (
            property?.property_type !== 'HOSTEL' &&
            selectedUnit?.max_guests &&
            guestCount > selectedUnit.max_guests
        ) {
            alert(`Максимальна кількість гостей для цього варіанту: ${selectedUnit.max_guests}.`);
            return;
        }

        // Передаём все нужные поля в BookingCheckout (и snake_case, и camelCase/алиасы)
        navigate('/checkout', {
            state: {
                propertyId: property.id,
                property_id: property.id,
                property,
                rental_unit_id: selectedUnit.id,
                rentalUnitId: selectedUnit.id,
                roomId: selectedUnit.id,
                check_in: checkIn,
                check_out: checkOut,
                checkIn,
                checkOut,
                guests: guestCount,
            },
        });
    };

    if (loading) return <div className="loader">Завантаження...</div>;
    if (error) return <div className="error-text">{error}</div>;
    if (!property) return <div>Об'єкт не знайдено</div>;

    const { title, city, country, address, amenities, images, rental_units, policy } = property;

    const getReviewRating = (rev) =>
        Number(rev?.overall_rating ?? rev?.rating ?? 10);

    const averageRating = reviews.length > 0
        ? (
              reviews.reduce((acc, rev) => acc + getReviewRating(rev), 0) /
              reviews.length
          ).toFixed(1)
        : (property.average_rating != null ? Number(property.average_rating).toFixed(1) : '9.8');

    const mainImage =
        images && images.length > 0 && images[0]?.image_url
            ? images[0].image_url
            : 'https://via.placeholder.com/1200x600';

    const nights =
        checkIn && checkOut && checkOut > checkIn
            ? Math.round((new Date(checkOut) - new Date(checkIn)) / 86400000)
            : 0;

    const pricePerNight = Number(selectedUnit?.price_per_night) || 0;
    const totalPrice = nights > 0 ? pricePerNight * nights : 0;

    const isHostel = property.property_type === 'HOSTEL';
    const guestsMaxAttr = isHostel ? undefined : (selectedUnit?.max_guests || 10);

    const datesValid = Boolean(checkIn && checkOut && checkIn >= today && checkOut > checkIn);

    return (
        <div className="property-details-page">
            <div className="pd-hero" style={{ backgroundImage: `url(${mainImage})` }}>
                <div className="pd-hero-overlay"></div>
                <div className="container pd-hero-container">
                    <button className="btn-back-pill-white" onClick={() => navigate(-1)}>
                        ↩ Назад
                    </button>
                </div>
            </div>

            <div className="container pd-main-content">
                <div className="pd-layout">

                    <div className="pd-left-col">

                        <div className="pd-header-block">
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                                <h1 className="pd-title">{title}</h1>
                                <button
                                    type="button"
                                    onClick={handleToggleFavorite}
                                    style={{
                                        background: 'none',
                                        border: 'none',
                                        fontSize: '36px',
                                        cursor: 'pointer',
                                        color: isFav ? '#e91e63' : '#ccc',
                                        padding: '5px',
                                        zIndex: 10,
                                        position: 'relative',
                                    }}
                                >
                                    {isFav ? '♥' : '♡'}
                                </button>
                            </div>

                            <div className="pd-stars">⭐⭐⭐</div>

                            <h2 className="pd-subtitle">Адреса</h2>
                            <div className="pd-address-box">
                                <div className="pd-address-icon">📍</div>
                                <div className="pd-address-text">
                                    <strong>{address}</strong>, {city}, {country}
                                </div>
                            </div>
                        </div>

                        {/* ЗРУЧНОСТІ */}
                        <div className="pd-section">
                            <h2 className="pd-section-title">Зручності</h2>
                            <div className="pd-amenities-list">
                                {amenities && amenities.length > 0 ? (
                                    amenities.map((amenity) => (
                                        <span key={amenity.id} className="pd-amenity-pill">
                                            {amenity.name === 'Басейн'
                                                ? '🏊'
                                                : amenity.name === 'Wi-Fi'
                                                ? '📶'
                                                : amenity.name === 'Парковка'
                                                ? '🚗'
                                                : '✓'}{' '}
                                            {amenity.name}
                                        </span>
                                    ))
                                ) : (
                                    <span style={{ color: '#888' }}>Зручності не вказані</span>
                                )}
                            </div>
                        </div>

                        {/* ПРАВИЛА ПРОЖИВАННЯ */}
                        <div className="pd-section">
                            <h2 className="pd-section-title">Правила проживання</h2>
                            <div className="pd-rules-grid">
                                <div className="pd-rule-card">
                                    <strong>Заїзд:</strong> після{' '}
                                    {policy?.check_in_time ? policy.check_in_time.slice(0, 5) : '14:00'}
                                    <br />
                                    <strong>Виїзд:</strong> до{' '}
                                    {policy?.check_out_time ? policy.check_out_time.slice(0, 5) : '12:00'}
                                </div>
                                <div className="pd-rule-card">
                                    <strong>Мінімальний вік:</strong>{' '}
                                    {policy?.minimum_age || 18} років
                                </div>
                                <div className="pd-rule-card">
                                    <strong>Діти:</strong>{' '}
                                    {policy?.children_allowed
                                        ? `дозволено (від ${policy.children_min_age ?? 0} р.)`
                                        : 'заборонено'}
                                </div>
                                <div className="pd-rule-card">
                                    <strong>Тварини:</strong>{' '}
                                    {policy?.pets_allowed ? 'дозволено' : 'заборонено'}
                                </div>
                            </div>
                        </div>

                        {/* ВІДГУКИ */}
                        <div className="pd-section pd-reviews-section">
                            <h2 className="pd-section-title">Відгуки</h2>
                            <div className="pd-reviews-header">
                                <div className="pd-score-big">
                                    {averageRating}
                                    <span>/10</span>
                                </div>
                                <p style={{ color: '#888' }}>
                                    На основі {reviews.length} відгуків
                                </p>
                            </div>

                            <div className="pd-reviews-cards">
                                {reviews.length > 0 ? (
                                    reviews.map((review) => (
                                        <div key={review.id} className="pd-review-card">
                                            <div className="review-author">
                                                <span>{getReviewRating(review)}/10</span> Відмінно
                                                <br />
                                                <small>
                                                    {review.user_name ||
                                                        review.user?.first_name ||
                                                        'Гість'}
                                                    ,{' '}
                                                    {review.created_at
                                                        ? new Date(review.created_at).toLocaleDateString()
                                                        : ''}
                                                </small>
                                            </div>
                                            <p>{review.comment || 'Чудове місце!'}</p>
                                        </div>
                                    ))
                                ) : (
                                    <p style={{ color: '#666' }}>
                                        Ще немає відгуків про це житло.
                                    </p>
                                )}
                            </div>
                        </div>

                        {/* СПИСОК НОМЕРІВ */}
                        <div className="pd-rooms-header">Виберіть номер</div>
                        <div className="pd-rooms-list">
                            {rental_units && rental_units.length > 0 ? (
                                rental_units.map((unit) => {
                                    const isSelected = selectedUnit?.id === unit.id;
                                    return (
                                        <div
                                            key={unit.id}
                                            className="pd-room-item"
                                            style={
                                                isSelected
                                                    ? { boxShadow: '0 0 0 2px #f5b942', borderRadius: '12px' }
                                                    : undefined
                                            }
                                        >
                                            <div className="pd-room-left">
                                                <img
                                                    src={unit.images?.[0]?.image_url || mainImage}
                                                    alt={unit.title}
                                                />
                                                <h3>{unit.title || 'Номер «Стандарт»'}</h3>
                                                <div className="pd-room-specs">
                                                    <span>👥 до {unit.max_guests} гостей</span>
                                                    {unit.bedrooms ? (
                                                        <span> · 🛏️ {unit.bedrooms} спал.</span>
                                                    ) : null}
                                                    {unit.bathrooms ? (
                                                        <span> · 🚿 {unit.bathrooms} ванн.</span>
                                                    ) : null}
                                                </div>
                                            </div>

                                            <div className="pd-room-right">
                                                <div className="pd-tariff-card">
                                                    <div className="pd-tariff-info">
                                                        <div className="tariff-title">
                                                            <span className="check">✔</span>{' '}
                                                            Стандартний тариф
                                                        </div>
                                                    </div>
                                                    <div className="pd-tariff-price">
                                                        <div className="price-val">
                                                            ${unit.price_per_night}
                                                        </div>
                                                        <div className="price-sub">за ніч</div>
                                                        <button
                                                            type="button"
                                                            className="btn-select-room"
                                                            onClick={() => handleSelectUnit(unit)}
                                                        >
                                                            {isSelected ? 'Обрано' : 'Обрати'}
                                                        </button>
                                                    </div>
                                                </div>
                                            </div>
                                        </div>
                                    );
                                })
                            ) : (
                                <p style={{ color: '#666' }}>
                                    Немає опублікованих варіантів розміщення.
                                </p>
                            )}
                        </div>

                    </div>

                    {/* ПРАВА КОЛОНКА */}
                    <div className="pd-right-col">
                        <div className="pd-booking-sidebar">
                            <div className="pd-availability-pill">
                                <span className="check-icon">✓</span>{' '}
                                {datesValid ? 'Дати доступні' : 'Оберіть дати'}
                            </div>

                            <form onSubmit={handleProceedToCheckout} className="pd-booking-form">
                                <div className="pd-inputs-row">
                                    <div className="pd-input-card">
                                        <span className="pd-input-icon">📅</span>
                                        <div className="pd-input-content">
                                            <label>В'їзд</label>
                                            <input
                                                type="date"
                                                required
                                                min={today}
                                                value={checkIn}
                                                onChange={(e) =>
                                                    handleCheckInChange(e.target.value)
                                                }
                                            />
                                        </div>
                                    </div>
                                    <div className="pd-input-card">
                                        <span className="pd-input-icon">📅</span>
                                        <div className="pd-input-content">
                                            <label>Виїзд</label>
                                            <input
                                                type="date"
                                                required
                                                min={checkIn || today}
                                                value={checkOut}
                                                onChange={(e) =>
                                                    setCheckOut(e.target.value)
                                                }
                                            />
                                        </div>
                                    </div>
                                </div>

                                <div className="pd-input-card full-width">
                                    <span className="pd-input-icon">👥</span>
                                    <div className="pd-input-content">
                                        <label>Кількість</label>
                                        <input
                                            type="number"
                                            min="1"
                                            max={guestsMaxAttr}
                                            value={guests}
                                            onChange={(e) =>
                                                setGuests(
                                                    Math.max(1, parseInt(e.target.value, 10) || 1)
                                                )
                                            }
                                        />
                                    </div>
                                </div>

                                <div className="pd-price-section">
                                    <div className="pd-price-main">
                                        ${pricePerNight}
                                    </div>
                                    <div className="pd-price-sub">
                                        за ніч
                                        {nights > 0 ? ` · ${nights} ніч. = $${totalPrice}` : ''}
                                    </div>
                                </div>

                                <button type="submit" className="pd-btn-dali">
                                    Далі
                                </button>
                            </form>
                        </div>
                    </div>

                </div>
            </div>
        </div>
    );
};

export default PropertyDetails;