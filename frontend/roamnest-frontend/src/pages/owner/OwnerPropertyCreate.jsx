import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { MapContainer, TileLayer, Marker } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import { createProperty, getAmenities } from '../../api/properties'; // Убедись, что эти функции есть в api
import { useAuth } from '../../hooks/useAuth';

const OwnerPropertyCreate = () => {
    const navigate = useNavigate();
    const { user } = useAuth();
    const markerRef = useRef(null);

    // Состояния для всех полей формы
    const [formData, setFormData] = useState({
        title: '',
        property_type: 'APARTMENT',
        description: '',
        additional_information: '',
        country: 'Україна',
        city: '',
        address: '',
        latitude: 50.4501, // Киев по умолчанию
        longitude: 30.5234,
        // Данные для RentalUnit
        price_per_night: 1000,
        max_guests: 2,
        bedrooms: 1,
        beds: 1,
        bathrooms: 1,
        rooms_count: 1,
        amenities: [], // Массив ID удобств
        // Данные для PropertyPolicy
        policy: {
            check_in_time: '14:00',
            check_out_time: '12:00',
            minimum_age: 18,
            children_allowed: true,
            pets_allowed: false,
            smoking_allowed: false,
        },
        cancellation_policy: 'FLEXIBLE', // Поле может отсутствовать в модели, но мы его добавим для UI
    });

    const [allAmenities, setAllAmenities] = useState([]);
    const [isSaving, setIsSaving] = useState(false);
    const [loading, setLoading] = useState(true);

    // Загружаем список доступных удобств с бэкенда
    useEffect(() => {
        const loadAmenities = async () => {
            try {
                const data = await getAmenities();
                setAllAmenities(Array.isArray(data) ? data : data.results || []);
            } catch (err) {
                console.error('Не вдалося завантажити зручності', err);
            } finally {
                setLoading(false);
            }
        };
        loadAmenities();
    }, []);

    const handleChange = (e) => {
        const { name, value, type, checked } = e.target;
        if (name.startsWith('policy.')) {
            const policyField = name.split('.')[1];
            setFormData(prev => ({
                ...prev,
                policy: { ...prev.policy, [policyField]: type === 'checkbox' ? checked : value }
            }));
        } else {
            setFormData(prev => ({ ...prev, [name]: type === 'checkbox' ? checked : value }));
        }
    };

    const handleAmenityToggle = (amenityId) => {
        const isSelected = formData.amenities.includes(amenityId);
        setFormData(prev => ({
            ...prev,
            amenities: isSelected
                ? prev.amenities.filter(id => id !== amenityId)
                : [...prev.amenities, amenityId]
        }));
    };

    const handleMapDrag = () => {
        const marker = markerRef.current;
        if (marker) {
            const { lat, lng } = marker.getLatLng();
            setFormData(prev => ({ ...prev, latitude: lat, longitude: lng }));
        }
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setIsSaving(true);

        // Формируем payload для бэкенда.
        // ВАЖНО: Структура зависит от того, как настроен твой PropertySerializer.
        // Если RentalUnit и PropertyPolicy создаются вместе с Property, мы передаем их вложенно.
        const payload = {
            title: formData.title,
            description: formData.description,
            additional_information: formData.additional_information,
            property_type: formData.property_type,
            address: formData.address,
            city: formData.city,
            country: formData.country,
            latitude: formData.latitude,
            longitude: formData.longitude,
            amenities: formData.amenities,
            // Вложенные данные (если бэкенд поддерживает вложенное создание)
            rental_units: [
                {
                    title: 'Стандартний номер',
                    price_per_night: parseFloat(formData.price_per_night),
                    max_guests: parseInt(formData.max_guests),
                    bedrooms: parseInt(formData.bedrooms),
                    beds: parseInt(formData.beds),
                    bathrooms: parseInt(formData.bathrooms),
                    rooms_count: parseInt(formData.rooms_count),
                    amenities: formData.amenities,
                    is_published: true,
                }
            ],
            policy: {
                check_in_time: formData.policy.check_in_time,
                check_out_time: formData.policy.check_out_time,
                minimum_age: parseInt(formData.policy.minimum_age),
                children_allowed: formData.policy.children_allowed,
                pets_allowed: formData.policy.pets_allowed,
                smoking_allowed: formData.policy.smoking_allowed,
            },
            // cancellation_policy: formData.cancellation_policy, // Раскомментируй, если поле есть в модели
            owner: user.id, // Явно передаем ID владельца
        };

        try {
            await createProperty(payload);
            alert('Гніздечко успішно створено!');
            navigate('/owner/dashboard');
        } catch (err) {
            console.error('Помилка створення:', err.response?.data);
            const errorMsg = err.response?.data
                ? Object.entries(err.response.data).map(([k, v]) => `${k}: ${v[0]}`).join('\n')
                : 'Невідома помилка';
            alert(`Бэкенд отклонил запрос:\n${errorMsg}`);
        } finally {
            setIsSaving(false);
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;

    return (
        <div className="owner-create-page">
            <div className="container">
                <button className="btn-back-pill-white" onClick={() => navigate(-1)} style={{ marginBottom: '20px' }}>
                    ↩ Назад
                </button>

                <form onSubmit={handleSubmit}>
                    <div className="owner-form-layout">
                        {/* ЛЕВАЯ КОЛОНКА */}
                        <div className="owner-form-col">
                            <h2 className="owner-form-title">Основна інформація</h2>
                            <div className="form-row-grid">
                                <div className="dark-input-box">
                                    <label>Назва об'єкту</label>
                                    <input type="text" name="title" value={formData.title} onChange={handleChange} required />
                                </div>
                                <div className="dark-input-box">
                                    <label>Тип об'єкта *</label>
                                    <select name="property_type" value={formData.property_type} onChange={handleChange}>
                                        <option value="APARTMENT">Апартаменти</option>
                                        <option value="HOUSE">Будинок</option>
                                        <option value="HOTEL">Готель</option>
                                        <option value="VILLA">Вілла</option>
                                    </select>
                                </div>
                            </div>

                            <div className="dark-input-box full-width" style={{ marginTop: '15px' }}>
                                <label>Опис</label>
                                <textarea name="description" value={formData.description} onChange={handleChange} rows="4" />
                            </div>

                            <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Місткість та планування</h2>
                            <div className="capacity-grid">
                                <div className="dark-input-box small">
                                    <label>Максимальна кількість гостей</label>
                                    <div className="input-with-icon">
                                        <span>👥</span> <input type="number" name="max_guests" value={formData.max_guests} onChange={handleChange} />
                                    </div>
                                </div>
                                <div className="dark-input-box small">
                                    <label>Кількість спалень</label>
                                    <div className="input-with-icon">
                                        <span>🛏️</span> <input type="number" name="bedrooms" value={formData.bedrooms} onChange={handleChange} />
                                    </div>
                                </div>
                                <div className="dark-input-box small">
                                    <label>Кількість ліжок</label>
                                    <div className="input-with-icon">
                                        <span>🛌</span> <input type="number" name="beds" value={formData.beds} onChange={handleChange} />
                                    </div>
                                </div>
                                <div className="dark-input-box small">
                                    <label>Кількість ванних кімнат</label>
                                    <div className="input-with-icon">
                                        <span>🚿</span> <input type="number" name="bathrooms" value={formData.bathrooms} onChange={handleChange} />
                                    </div>
                                </div>
                            </div>

                            <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Зручності</h2>
                            <div className="dark-input-box full-width">
                                <div className="amenities-checkbox-grid">
                                    {allAmenities.map(amenity => (
                                        <label key={amenity.id}>
                                            <input
                                                type="checkbox"
                                                checked={formData.amenities.includes(amenity.id)}
                                                onChange={() => handleAmenityToggle(amenity.id)}
                                            />
                                            {amenity.name}
                                        </label>
                                    ))}
                                </div>
                            </div>

                            <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Правила дому та безпека</h2>
                            <div className="rules-input-row">
                                <div className="dark-input-box small">
                                    <label>Заїзд</label>
                                    <input type="time" name="policy.check_in_time" value={formData.policy.check_in_time} onChange={handleChange} />
                                </div>
                                <div className="dark-input-box small">
                                    <label>Виїзд</label>
                                    <input type="time" name="policy.check_out_time" value={formData.policy.check_out_time} onChange={handleChange} />
                                </div>
                                <div className="dark-input-box small">
                                    <label>Мін. вік</label>
                                    <input type="number" name="policy.minimum_age" value={formData.policy.minimum_age} onChange={handleChange} />
                                </div>
                                <div className="dark-input-box small">
                                    <label>Тварини</label>
                                    <select name="policy.pets_allowed" value={formData.policy.pets_allowed} onChange={handleChange}>
                                        <option value={true}>Дозволено</option>
                                        <option value={false}>Заборонено</option>
                                    </select>
                                </div>
                            </div>

                            <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Галерея</h2>
                            <button type="button" className="btn-upload-photo">
                                Завантажити фотографію <br /> <span style={{ fontSize: '20px' }}>⬇</span>
                            </button>
                        </div>

                        {/* ПРАВАЯ КОЛОНКА */}
                        <div className="owner-form-col">
                            <h2 className="owner-form-title">Розташування</h2>
                            <div className="form-row-grid">
                                <div className="dark-input-box">
                                    <label>Країна</label>
                                    <input type="text" name="country" value={formData.country} onChange={handleChange} />
                                </div>
                                <div className="dark-input-box">
                                    <label>Місто</label>
                                    <input type="text" name="city" value={formData.city} onChange={handleChange} />
                                </div>
                            </div>
                            <div className="dark-input-box full-width" style={{ marginTop: '15px' }}>
                                <label>Адреса</label>
                                <input type="text" name="address" value={formData.address} onChange={handleChange} />
                            </div>

                            {/* Карта */}
                            <div className="dark-map-wrapper">
                                <label style={{ color: '#F6EAD4', fontSize: '13px', marginBottom: '10px', display: 'block' }}>Додайте через карту</label>
                                <div style={{ height: '200px', borderRadius: '12px', overflow: 'hidden' }}>
                                    <MapContainer
                                        center={[formData.latitude, formData.longitude]}
                                        zoom={13}
                                        style={{ height: '100%', width: '100%' }}
                                    >
                                        <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                                        <Marker
                                            draggable={true}
                                            eventHandlers={{ dragend: handleMapDrag }}
                                            position={[formData.latitude, formData.longitude]}
                                            ref={markerRef}
                                        />
                                    </MapContainer>
                                </div>
                            </div>

                            <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Ціни</h2>
                            <div className="dark-input-box full-width">
                                <label>Ціна за ніч</label>
                                <div className="input-with-icon">
                                    <span>$</span> <input type="number" name="price_per_night" value={formData.price_per_night} onChange={handleChange} />
                                </div>
                            </div>

                            <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Скасування</h2>
                            <div className="cancellation-list">
                                <label className="cancel-radio">
                                    <input type="radio" name="cancellation_policy" value="FLEXIBLE" checked={formData.cancellation_policy === 'FLEXIBLE'} onChange={handleChange} />
                                    <div><strong>Гнучка</strong><p>Повернення до 5 днів</p></div>
                                </label>
                                <label className="cancel-radio">
                                    <input type="radio" name="cancellation_policy" value="MODERATE" checked={formData.cancellation_policy === 'MODERATE'} onChange={handleChange} />
                                    <div><strong>Помірна</strong><p>Повернення 50% за 7 днів</p></div>
                                </label>
                                <label className="cancel-radio">
                                    <input type="radio" name="cancellation_policy" value="STRICT" checked={formData.cancellation_policy === 'STRICT'} onChange={handleChange} />
                                    <div><strong>Сувора</strong><p>Без повернення</p></div>
                                </label>
                            </div>

                            <button type="submit" className="owner-save-btn" disabled={isSaving}>
                                {isSaving ? 'Збереження...' : 'Створити гніздечко'}
                            </button>
                        </div>
                    </div>
                </form>
            </div>
        </div>
    );
};

export default OwnerPropertyCreate;