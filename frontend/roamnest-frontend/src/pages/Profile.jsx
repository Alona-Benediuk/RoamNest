import { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { getProfile } from '../api/profile';
import { getMyBookings, cancelBooking } from '../api/bookings';
import { useAuth } from '../hooks/useAuth';
import { useFavorites } from '../hooks/useFavorites'; 

const Profile = () => {
    const { user, logout } = useAuth();
    const navigate = useNavigate();
    
    const [profile, setProfile] = useState(null);
    const [bookings, setBookings] = useState([]);
    const [loading, setLoading] = useState(true);

    const { favorites, toggleFavorite } = useFavorites();

    useEffect(() => {
        const loadData = async () => {
            if (!user) return;
            
            try {
                const [profileData, bookingsData] = await Promise.all([
                    getProfile(),
                    getMyBookings(user.id)
                ]);

                setProfile(profileData);
                setBookings(Array.isArray(bookingsData) ? bookingsData : bookingsData.results || []);

            } catch (err) {
                console.error('Помилка завантаження даних кабінету', err);
                if (err.response?.status === 401) {
                    logout();
                    navigate('/register');
                }
            } finally {
                setLoading(false);
            }
        };
        loadData();
    }, [user, logout, navigate]);

    const handleLogout = () => {
        logout();
        navigate('/');
    };

    const handleCancelBooking = async (bookingId) => {
        if (!window.confirm('Ви впевнені, що хочете скасувати це бронювання?')) return;
        
        try {
            await cancelBooking(bookingId);
            setBookings(prev => prev.map(b => 
                b.id === bookingId ? { ...b, status: 'CANCELLED' } : b
            ));
            alert('Бронювання скасовано.');
        } catch (err) {
            console.error('Помилка скасування:', err);
            alert('Не вдалося скасувати бронювання.');
        }
    };

    const handleLeaveReview = (propertyId) => {
        if (propertyId) {
            navigate(`/properties/${propertyId}`);
        } else {
            alert('Не вдалося знайти ID житла для відгуку.');
        }
    };

    const handleRemoveFavorite = async (propertyId) => {
        await toggleFavorite(propertyId);
    };

    if (loading) return <div className="loader">Завантаження...</div>;
    if (!profile) return <div className="loader">Немає доступу до даних...</div>;

    const activeBookings = bookings.filter(b => b.status === 'CONFIRMED' || b.status === 'PENDING');
    const historyBookings = bookings.filter(b => b.status === 'COMPLETED' || b.status === 'CANCELLED');

    // Вспомогательная функция для получения картинки из любого возможного места
    const getBookingImage = (booking) => {
        if (booking.property_image) return booking.property_image;
        if (booking.rental_unit?.property?.images?.[0]?.image_url) return booking.rental_unit.property.images[0].image_url;
        if (booking.property?.images?.[0]?.image_url) return booking.property.images[0].image_url;
        if (booking.rental_unit_details?.property?.images?.[0]?.image_url) return booking.rental_unit_details.property.images[0].image_url;
        // Дефолтная красивая картинка, если ничего не нашли
        return 'https://images.unsplash.com/photo-1510798831971-661eb04b3739?q=80&w=200'; 
    };

    return (
        <div className="profile-page">
            <div className="container profile-layout">
                
                {/* ЛЕВАЯ КОЛОНКА (Сайдбар) */}
                <aside className="profile-sidebar">
                    <button className="btn-back-pill-white profile-back" onClick={() => navigate(-1)}>
                        ↩ Назад
                    </button>

                    <div className="profile-avatar">
                        <div style={{ width: '100%', height: '100%', backgroundColor: '#d1c7b8', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: '50px', color: '#fff' }}>
                            {profile.first_name ? profile.first_name[0] : 'U'}
                        </div>
                    </div>

                    <div className="profile-info-section">
                        <h3 className="profile-section-title">Загальна інформація <span className="info-icon">ⓘ</span></h3>
                        <div className="info-grid">
                            <div className="info-item">
                                <span className="info-label">Ім'я</span>
                                <span className="info-value">{profile.first_name || '—'}</span>
                            </div>
                            <div className="info-item">
                                <span className="info-label">Прізвище</span>
                                <span className="info-value">{profile.last_name || '—'}</span>
                            </div>
                            <div className="info-item">
                                <span className="info-label">Роль</span>
                                <span className="info-value">{profile.role || 'USER'}</span>
                            </div>
                        </div>
                    </div>

                    <div className="profile-info-section">
                        <h3 className="profile-section-title">Контакти</h3>
                        <div className="info-item">
                            <span className="info-label">Телефон</span>
                            <span className="info-value">{profile.phone || 'Не вказано'}</span>
                        </div>
                        <div className="info-item" style={{ marginTop: '10px' }}>
                            <span className="info-label">Пошта</span>
                            <span className="info-value">{profile.email || user?.email || '—'}</span>
                        </div>
                    </div>

                    <div className="profile-actions">
                        <button className="btn-outline" onClick={handleLogout}>Вихід</button>
                    </div>
                </aside>

                {/* ПРАВАЯ КОЛОНКА (Контент) */}
                <main className="profile-main">
                    
                    {/* Заброньоване житло */}
                    <div className="profile-card">
                        <div className="card-header-orange">
                            <h2 className="card-title-text">Заброньоване житло</h2>
                            <span className="dropdown-arrow-orange">▼</span>
                        </div>
                        
                        {activeBookings.length > 0 ? (
                            activeBookings.map(booking => (
                                <div key={booking.id} className="guest-booking-item">
                                    {/* ИСПОЛЬЗУЕМ НАДЕЖНУЮ ФУНКЦИЮ ДЛЯ КАРТИНКИ */}
                                    <img src={getBookingImage(booking)} alt="Property" style={{ objectFit: 'cover' }} />
                                    <div className="guest-booking-info">
                                        <h4>{booking.property_title || `Житло #${booking.rental_unit}`}</h4>
                                        <p>📍 {booking.city || 'Місто не вказано'}</p>
                                        <p style={{ fontSize: '12px', color: '#888' }}>{booking.address || '2d Lakelet street'}</p>
                                        
                                        <button 
                                            className="btn-outline-small" 
                                            onClick={() => handleCancelBooking(booking.id)}
                                        >
                                            Відмінити бронювання
                                        </button>
                                    </div>
                                    <div className="guest-booking-details">
                                        <div className="price-tag">${booking.total_price || 1023}</div>
                                        <div className="date-range">
                                            <span>{booking.check_in ? booking.check_in.slice(5) : '17.08'}</span>
                                            <span className="line"></span>
                                            <span>{booking.check_out ? booking.check_out.slice(5) : '20.08'}</span>
                                        </div>
                                    </div>
                                </div>
                            ))
                        ) : (
                            <p style={{ padding: '20px', color: '#666' }}>У вас немає активних бронювань.</p>
                        )}
                    </div>

                    {/* Історія */}
                    <div className="profile-card">
                        <div className="card-header-orange">
                            <h2 className="card-title-text">Історія</h2>
                            <span className="dropdown-arrow-orange">▼</span>
                        </div>
                        {historyBookings.length > 0 ? (
                            historyBookings.map(booking => (
                                <div key={booking.id} className="guest-booking-item">
                                    {/* ИСПОЛЬЗУЕМ НАДЕЖНУЮ ФУНКЦИЮ ДЛЯ КАРТИНКИ */}
                                    <img src={getBookingImage(booking)} alt="Property" style={{ objectFit: 'cover' }} />
                                    <div className="guest-booking-info">
                                        <h4>{booking.property_title || `Житло #${booking.rental_unit}`}</h4>
                                        <p>📍 {booking.city || 'Місто не вказано'}</p>
                                        <p style={{ fontSize: '12px', color: '#888' }}>{booking.address || '2d Lakelet street'}</p>
                                        
                                        <button 
                                            className="btn-outline-small" 
                                            onClick={() => handleLeaveReview(booking.property_id || booking.rental_unit)}
                                        >
                                            Залишити відгук
                                        </button>
                                    </div>
                                    <div className="guest-booking-details">
                                        <div className="price-tag">${booking.total_price || 1023}</div>
                                        <div className="date-range">
                                            <span>{booking.check_in ? booking.check_in.slice(5) : '16.02.2022'}</span>
                                            <span className="line"></span>
                                            <span>{booking.check_out ? booking.check_out.slice(5) : '20.02.2022'}</span>
                                        </div>
                                    </div>
                                </div>
                            ))
                        ) : (
                            <p style={{ padding: '20px', color: '#666' }}>Історія бронювань порожня.</p>
                        )}
                    </div>

                    {/* СПИСОК БАЖАНЬ */}
                    <div className="profile-card">
                        <div className="card-header-orange">
                            <h2 className="card-title-text">Список бажань</h2>
                            <span className="dropdown-arrow-orange">▼</span>
                        </div>
                        {favorites.length > 0 ? (
                            favorites.map(fav => {
                                const prop = fav.property || fav; 
                                
                                const mainImage = prop.images && prop.images.length > 0 
                                    ? prop.images[0].image_url 
                                    : 'https://images.unsplash.com/photo-1510798831971-661eb04b3739?q=80&w=300';
                                const price = prop.rental_units?.[0]?.price_per_night || 341;
                                const rating = 9.8; 

                                return (
                                    <Link 
                                        to={`/properties/${prop.id}`} 
                                        key={prop.id} 
                                        className="wishlist-item" 
                                        style={{ textDecoration: 'none', color: 'inherit', display: 'flex', cursor: 'pointer' }}
                                    >
                                        <img src={mainImage} alt={prop.title} />
                                        <div className="wishlist-info">
                                            <div className="wishlist-header">
                                                <h4>{prop.title}</h4>
                                                
                                                <button 
                                                    className="heart-icon active" 
                                                    onClick={(e) => {
                                                        e.preventDefault(); 
                                                        e.stopPropagation(); 
                                                        handleRemoveFavorite(prop.id);
                                                    }}
                                                    title="Видалити з обраного"
                                                    style={{ background: 'none', border: 'none', fontSize: '24px', cursor: 'pointer' }}
                                                >
                                                    ♥
                                                </button>
                                            </div>
                                            <p>📍 {prop.city}, {prop.country}</p>
                                            <p style={{ fontSize: '12px' }}>
                                                {prop.rental_units?.length || 0} кімнат • до {prop.rental_units?.[0]?.max_guests || 3} гостей
                                            </p>
                                            
                                            <div className="wishlist-footer">
                                                <div className="wishlist-features">
                                                    <span>📶</span><span>☕</span><span>🏊</span>
                                                </div>
                                                <div className="wishlist-price">
                                                    <span className="price">${price}</span>
                                                    <span className="rating">{rating}/10 <br/><small>Високий</small></span>
                                                </div>
                                            </div>
                                        </div>
                                    </Link>
                                );
                            })
                        ) : (
                            <p style={{ padding: '20px', color: '#666' }}>
                                Ваш список бажань порожній. Додавайте житло, натискаючи на сердечко ♡.
                            </p>
                        )}
                    </div>

                </main>
            </div>
        </div>
    );
};

export default Profile;