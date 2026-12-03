import { useParams, useNavigate } from 'react-router-dom';
import { useEffect, useState } from 'react';
import { getPropertyById } from '../api/properties';
import { getPropertyReviews } from '../api/reviews'; 
import { useAuth } from '../hooks/useAuth';
import { useFavorites } from '../hooks/useFavorites'; 

const PropertyDetails = () => {
    const { id } = useParams();
    const { user } = useAuth();
    const navigate = useNavigate();
    
    // <-- ДОБАВЛЕНО: Глобальный контекст избранного
    const { isFavorite, toggleFavorite } = useFavorites();
    const isFav = isFavorite(id);

    const [property, setProperty] = useState(null);
    const [reviews, setReviews] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    
    // Состояния для формы бронирования
    const [selectedUnit, setSelectedUnit] = useState(null);
    const [checkIn, setCheckIn] = useState('');
    const [checkOut, setCheckOut] = useState('');
    const [guests, setGuests] = useState(2);

    useEffect(() => {
        const loadData = async () => {
            try {
                const [propertyData, reviewsData] = await Promise.all([
                    getPropertyById(id),
                    getPropertyReviews(id).catch(() => []) 
                ]);

                setProperty(propertyData);
                setReviews(Array.isArray(reviewsData) ? reviewsData : reviewsData.results || []);
                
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

    // <-- ДОБАВЛЕНО: Обработчик клика по сердечку
    const handleToggleFavorite = async () => {
        if (!user) {
            navigate('/register');
            return;
        }
        await toggleFavorite(id, property);
    };

    const handleProceedToCheckout = (e) => {
        e.preventDefault();
        if (!user) {
            navigate('/register'); 
            return;
        }
        if (!selectedUnit) {
            alert('Будь ласка, оберіть номер.');
            return;
        }

        navigate('/checkout', {
            state: { property, roomId: selectedUnit.id, checkIn, checkOut, guests }
        });
    };

    if (loading) return <div className="loader">Завантаження...</div>;
    if (error) return <div className="error-text">{error}</div>;
    if (!property) return <div>Об'єкт не знайдено</div>;

    const { title, city, country, address, amenities, images, rental_units, policy } = property;
    
    const averageRating = reviews.length > 0 
        ? (reviews.reduce((acc, rev) => acc + (rev.rating || 10), 0) / reviews.length).toFixed(1)
        : 9.8; 

    const mainImage = images && images.length > 0 ? images[0].image_url : 'https://via.placeholder.com/1200x600';

    return (
        <div className="property-details-page">
            <div className="pd-hero" style={{ backgroundImage: `url(${mainImage})` }}>
                <div className="pd-hero-overlay"></div>
                <div className="container pd-hero-container">
                    <button className="btn-back-pill-white" onClick={() => navigate(-1)}>↩ Назад</button>
                </div>
            </div>

            <div className="container pd-main-content">
                <div className="pd-layout">
                    
                    <div className="pd-left-col">
                        
                        <div className="pd-header-block">
                            {/* <-- ДОБАВЛЕНО: Обертка для заголовка и сердечка */}
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                                <h1 className="pd-title">{title}</h1>
                                <button 
                                    onClick={handleToggleFavorite}
                                    style={{ 
                                        background: 'none', border: 'none', fontSize: '36px', cursor: 'pointer',
                                        color: isFav ? '#e91e63' : '#ccc', padding: '5px', zIndex: 10, position: 'relative'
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

                        {/* УДОБСТВА ИЗ БД */}
                        <div className="pd-section">
                            <h2 className="pd-section-title">Зручності</h2>
                            <div className="pd-amenities-list">
                                {amenities && amenities.map((amenity) => (
                                    <span key={amenity.id} className="pd-amenity-pill">
                                        {amenity.name === 'Басейн' ? '🏊' : 
                                            amenity.name === 'Wi-Fi' ? '📶' : 
                                            amenity.name === 'Парковка' ? '🚗' : '✓'} {amenity.name}
                                    </span>
                                ))}
                            </div>
                        </div>

                        {/* ПРАВИЛА ИЗ БД */}
                        <div className="pd-section">
                            <h2 className="pd-section-title">Правила проживання</h2>
                            <div className="pd-rules-grid">
                                <div className="pd-rule-card">
                                    <strong>Заїзд:</strong> після {policy?.check_in_time ? policy.check_in_time.slice(0, 5) : '14:00'}<br/>
                                    <strong>Виїзд:</strong> до {policy?.check_out_time ? policy.check_out_time.slice(0, 5) : '12:00'}
                                </div>
                                <div className="pd-rule-card">
                                    <strong>Мінімальний вік:</strong> {policy?.minimum_age || 18} років
                                </div>
                                <div className="pd-rule-card">
                                    <strong>Діти:</strong> {policy?.children_allowed ? `дозволено (від ${policy.children_min_age} р.)` : 'заборонено'}
                                </div>
                                <div className="pd-rule-card">
                                    <strong>Тварини:</strong> {policy?.pets_allowed ? 'дозволено' : 'заборонено'}
                                </div>
                            </div>
                        </div>

                        {/* ОТЗЫВЫ ИЗ БД */}
                        <div className="pd-section pd-reviews-section">
                            <h2 className="pd-section-title">Відгуки</h2>
                            <div className="pd-reviews-header">
                                <div className="pd-score-big">{averageRating}<span>/10</span></div>
                                <p style={{ color: '#888' }}>На основі {reviews.length} відгуків</p>
                            </div>
                            
                            <div className="pd-reviews-cards">
                                {reviews.length > 0 ? (
                                    reviews.map((review) => (
                                        <div key={review.id} className="pd-review-card">
                                            <div className="review-author">
                                                <span>{review.rating || 10}/10</span> Відмінно<br/>
                                                <small>{review.user_name || 'Гість'}, {new Date(review.created_at).toLocaleDateString()}</small>
                                            </div>
                                            <p>{review.comment || 'Чудове місце!'}</p>
                                        </div>
                                    ))
                                ) : (
                                    <p style={{ color: '#666' }}>Ще немає відгуків про це житло.</p>
                                )}
                            </div>
                        </div>

                        {/* СПИСОК НОМЕРОВ */}
                        <div className="pd-rooms-header">Виберіть номер</div>
                        <div className="pd-rooms-list">
                            {rental_units && rental_units.map((unit) => (
                                <div key={unit.id} className="pd-room-item">
                                    <div className="pd-room-left">
                                        <img src={unit.images?.[0]?.image_url || mainImage} alt={unit.title} />
                                        <h3>{unit.title || 'Номер «Стандарт»'}</h3>
                                        <div className="pd-room-specs">
                                            <span>👥 до {unit.max_guests} гостей</span>
                                        </div>
                                    </div>

                                    <div className="pd-room-right">
                                        <div className="pd-tariff-card">
                                            <div className="pd-tariff-info">
                                                <div className="tariff-title"><span className="check">✔</span> Стандартний тариф</div>
                                            </div>
                                            <div className="pd-tariff-price">
                                                <div className="price-val">${unit.price_per_night}</div>
                                                <div className="price-sub">за ніч</div>
                                                <button 
                                                    className="btn-select-room" 
                                                    onClick={() => { setSelectedUnit(unit); window.scrollTo({ top: 0, behavior: 'smooth' }); }}
                                                >
                                                    Обрати
                                                </button>
                                            </div>
                                        </div>
                                    </div>
                                </div>
                            ))}
                        </div>

                    </div>

                    {/* ПРАВАЯ КОЛОНКА */}
                    <div className="pd-right-col">
                        <div className="pd-booking-sidebar">
                            <div className="pd-availability-pill">
                                <span className="check-icon">✓</span> Дати доступні
                            </div>

                            <form onSubmit={handleProceedToCheckout} className="pd-booking-form">
                                <div className="pd-inputs-row">
                                    <div className="pd-input-card">
                                        <span className="pd-input-icon">📅</span>
                                        <div className="pd-input-content">
                                            <label>В'їзд</label>
                                            <input type="date" required value={checkIn} onChange={(e) => setCheckIn(e.target.value)} />
                                        </div>
                                    </div>
                                    <div className="pd-input-card">
                                        <span className="pd-input-icon">📅</span>
                                        <div className="pd-input-content">
                                            <label>Виїзд</label>
                                            <input type="date" required value={checkOut} onChange={(e) => setCheckOut(e.target.value)} />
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
                                            max={selectedUnit?.max_guests || 10}
                                            value={guests} 
                                            onChange={(e) => setGuests(parseInt(e.target.value))} 
                                        />
                                    </div>
                                </div>

                                <div className="pd-price-section">
                                    <div className="pd-price-main">${selectedUnit?.price_per_night || 0}</div>
                                    <div className="pd-price-sub">за ніч</div>
                                </div>

                                <button type="submit" className="pd-btn-dali">Далі</button>
                            </form>
                        </div>
                    </div>

                </div>
            </div>
        </div>
    );
};

export default PropertyDetails;