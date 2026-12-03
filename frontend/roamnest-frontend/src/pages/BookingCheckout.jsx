import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { createBooking } from '../api/bookings';

const BookingCheckout = () => {
    const location = useLocation();
    const navigate = useNavigate();
    const { user } = useAuth();
    
    const { property, roomId, checkIn, checkOut, guests } = location.state || {};

    if (!property || !roomId) {
        navigate('/');
        return null;
    }

    const selectedUnit = property.rental_units?.find(u => u.id === roomId);
    const maxGuests = selectedUnit?.max_guests || 10;
    const finalGuests = Math.min(parseInt(guests) || 1, maxGuests);

    const [formData, setFormData] = useState({
        firstName: user?.username || '',
        lastName: '',
        email: user?.email || '',
        phone: '',
        country: 'Україна',
        city: '',
        address: ''
    });

    const [isLoading, setIsLoading] = useState(false);
    // НОВОЕ СОСТОЯНИЕ ДЛЯ УСПЕШНОГО ЭКРАНА
    const [bookingSuccess, setBookingSuccess] = useState(null); 

    const handleChange = (e) => {
        setFormData({ ...formData, [e.target.name]: e.target.value });
    };

    const startDate = new Date(checkIn);
    const endDate = new Date(checkOut);
    const nights = Math.max(1, Math.ceil((endDate - startDate) / (1000 * 60 * 60 * 24))) || 1;
    
    const pricePerNight = selectedUnit?.price_per_night || 341;
    const basePrice = pricePerNight * nights;
    const taxes = Math.round(basePrice * 0.1);
    const totalPrice = basePrice + taxes;

    const handleSubmit = async (e) => {
        e.preventDefault();
        setIsLoading(true);

        try {
            const payload = {
                rental_unit: roomId, 
                check_in: checkIn,
                check_out: checkOut,
                guests: finalGuests,
                contact_name: `${formData.firstName} ${formData.lastName}`,
                contact_phone: formData.phone,
                contact_email: formData.email,
                special_requests: `Адреса: ${formData.city}, ${formData.address}`,
                total_price: parseFloat(totalPrice),
                user: user?.id,
                status: 'PENDING'
            };

            const response = await createBooking(payload);
            
            // СОХРАНЯЕМ УСПЕХ, ЧТОБЫ ПОКАЗАТЬ КРАСИВЫЙ ЭКРАН
            setBookingSuccess(response); 
        } catch (err) {
            console.error("Помилка від бекенду:", err.response?.data);
            const errorData = err.response?.data;
            let errorMessage = 'Помилка при створенні бронювання.';
            if (errorData) {
                if (typeof errorData === 'object') {
                    errorMessage = Object.entries(errorData).map(([key, value]) => `${key}: ${value}`).join('\n');
                } else {
                    errorMessage = errorData;
                }
            }
            alert(`Бэкенд отклонил запрос:\n${errorMessage}`);
        } finally {
            setIsLoading(false);
        }
    };

    // ==========================================
    // ЭКРАН УСПЕШНОГО БРОНИРОВАНИЯ (По твоему скрину)
    // ==========================================
    if (bookingSuccess) {
        return (
            <div className="success-page">
                <div className="success-overlay"></div>
                <div className="success-content">
                    <h1 className="success-title">Гніздечко звите, час вирушати в дорогу!</h1>
                    <p className="success-subtitle">
                        Бронювання <strong>#RN-{bookingSuccess.id || Math.floor(Math.random() * 10000)}</strong> успішно підтверджено.<br/>
                        Ми вже надіслали квитанцію та детальну інструкцію<br/>
                        щодо заселення на вашу пошту {formData.email}.
                    </p>

                    <div className="success-info-card">
                        <div className="info-row">
                            <span>Об'єкт:</span>
                            <strong>{property.title}</strong>
                        </div>
                        <div className="info-row">
                            <span>Дати:</span>
                            <strong>{checkIn} - {checkOut} ({nights} ночей)</strong>
                        </div>
                        <div className="info-row">
                            <span>Гості:</span>
                            <strong>{finalGuests} дорослих</strong>
                        </div>
                        <div className="success-price-badge">
                            Сплачено: ${totalPrice}
                        </div>
                    </div>

                    <button 
                        className="btn-success-primary" 
                        onClick={() => navigate('/profile')} // ВЕДЕМ В КАБИНЕТ ГОСТЯ
                    >
                        Перейти до моїх бронювань
                    </button>
                    
                    <button className="btn-success-secondary">
                        Написати власнику
                    </button>
                </div>
            </div>
        );
    }

    // ==========================================
    // ФОРМА ОФОРМЛЕНИЯ
    // ==========================================
    return (
        <div className="checkout-page">
            <div className="container checkout-container">
                
                <div className="checkout-top-banner">
                    <h1>Повернення коштів</h1>
                    <div className="progress-steps">
                        <div className="step active"><span>1</span> Дані</div>
                        <div className="step active"><span>2</span> Оплата</div>
                        <div className="step active"><span>3</span> Підтвердження</div>
                    </div>
                </div>

                <form className="checkout-layout" onSubmit={handleSubmit}>
                    
                    <div className="checkout-left">
                        
                        <div className="checkout-section">
                            <h2>Хто бронює</h2>
                            <div className="checkout-grid-2">
                                <div className="checkout-input-box">
                                    <label>Ім'я</label>
                                    <input type="text" name="firstName" value={formData.firstName} onChange={handleChange} placeholder="Олександр" required />
                                </div>
                                <div className="checkout-input-box">
                                    <label>Прізвище</label>
                                    <input type="text" name="lastName" value={formData.lastName} onChange={handleChange} placeholder="Олександр" required />
                                </div>
                                <div className="checkout-input-box">
                                    <label>Email</label>
                                    <input type="email" name="email" value={formData.email} onChange={handleChange} placeholder="example@gmail.com" required />
                                </div>
                                <div className="checkout-input-box">
                                    <label>Телефон</label>
                                    <input type="tel" name="phone" value={formData.phone} onChange={handleChange} placeholder="+380" required />
                                </div>
                            </div>
                        </div>

                        <div className="checkout-section">
                            <h2>Оплата</h2>
                            <div className="payment-methods">
                                <label className="payment-radio">
                                    <input type="radio" name="payment" defaultChecked />
                                    <span>Банківська картка</span>
                                </label>
                                <div className="payment-inputs">
                                    <div className="checkout-input-box">
                                        <label>Номер карти</label>
                                        <input type="text" placeholder="0000 0000 0000 0000" />
                                    </div>
                                    <div className="checkout-grid-2">
                                        <div className="checkout-input-box">
                                            <label>Термін дії</label>
                                            <input type="text" placeholder="MM/YY" />
                                        </div>
                                        <div className="checkout-input-box">
                                            <label>CVV</label>
                                            <input type="password" placeholder="***" maxLength="3" />
                                        </div>
                                    </div>
                                </div>
                            </div>
                        </div>

                        <div className="checkout-section">
                            <h2>Платника адреса</h2>
                            <div className="checkout-grid-2">
                                <div className="checkout-input-box">
                                    <label>Країна</label>
                                    <input type="text" name="country" value={formData.country} onChange={handleChange} />
                                </div>
                                <div className="checkout-input-box">
                                    <label>Місто</label>
                                    <input type="text" name="city" value={formData.city} onChange={handleChange} placeholder="Київ" required />
                                </div>
                                <div className="checkout-input-box full-width">
                                    <label>Адреса</label>
                                    <input type="text" name="address" value={formData.address} onChange={handleChange} placeholder="Вулиця, будинок, квартира" required />
                                </div>
                            </div>
                        </div>

                        <div className="checkout-section">
                            <h2>Правила проживання</h2>
                            <div className="rules-list">
                                <div className="rule-item"><span>Заїзд:</span> після 15:00</div>
                                <div className="rule-item"><span>Виїзд:</span> до 12:00</div>
                                <div className="rule-item"><span>Заборонено палити</span></div>
                                <div className="rule-item"><span>Можна з тваринами</span></div>
                                <div className="rule-item"><span>Тихі години:</span> 22:00 - 08:00</div>
                            </div>
                            <p className="rules-warning">
                                Натискаючи кнопку «Забронювати», ви погоджуєтесь з правилами проживання та політикою скасування.
                            </p>
                            
                            <button type="submit" className="btn-checkout-submit" disabled={isLoading}>
                                {isLoading ? 'Обробка...' : 'Забронювати'}
                            </button>
                        </div>

                    </div>

                    <div className="checkout-right">
                        <div className="checkout-summary">
                            <div className="summary-property">
                                <img src={property.images?.[0]?.image_url || 'https://via.placeholder.com/150'} alt={property.title} />
                                <div className="summary-property-info">
                                    <h3>{property.title}</h3>
                                    <p>{property.city}, {property.country}</p>
                                    <div className="summary-rating">9.8/10 <span>Високий рейтинг</span></div>
                                </div>
                            </div>

                            <div className="summary-details">
                                <div className="summary-row">
                                    <span>Заїзд</span>
                                    <strong>{checkIn || 'Не вказано'}</strong>
                                </div>
                                <div className="summary-row">
                                    <span>Виїзд</span>
                                    <strong>{checkOut || 'Не вказано'}</strong>
                                </div>
                                <div className="summary-row">
                                    <span>Кількість гостей</span>
                                    <strong>{finalGuests} особи</strong>
                                </div>
                            </div>

                            <div className="summary-pricing">
                                <h4>Деталізація вартості</h4>
                                <div className="summary-price-row">
                                    <span>${pricePerNight} x {nights} ночей</span>
                                    <span>${basePrice}</span>
                                </div>
                                <div className="summary-price-row">
                                    <span>Податки</span>
                                    <span>${taxes}</span>
                                </div>
                                <div className="summary-total">
                                    <span>Разом</span>
                                    <strong>${totalPrice}</strong>
                                </div>
                            </div>

                            <button type="button" className="btn-summary-cancel" onClick={() => navigate(-1)}>
                                ↩ Скасувати
                            </button>

                            <div className="summary-guarantee">
                                <span className="guarantee-icon">🛡️</span>
                                <div>
                                    <strong>Надійна оплата</strong>
                                    <p>Ваші дані захищені</p>
                                </div>
                            </div>
                        </div>
                    </div>
                </form>
            </div>
        </div>
    );
};

export default BookingCheckout;