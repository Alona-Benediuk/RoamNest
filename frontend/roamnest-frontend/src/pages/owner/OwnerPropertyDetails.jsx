import { useParams, useNavigate } from 'react-router-dom';
import { useEffect, useState, useRef } from 'react';
import { MapContainer, TileLayer, Marker } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import { getPropertyById, createProperty, updateProperty, getAmenities } from '../../api/properties'; 
import { useAuth } from '../../hooks/useAuth';

const OwnerPropertyDetails = () => {
    const { id } = useParams();
    const { user } = useAuth();
    const navigate = useNavigate();
    
    const isNew = !id || id === 'new'; 

    const [allAmenities, setAllAmenities] = useState([]);
    const [selectedImages, setSelectedImages] = useState([]); // Состояние для фото
    const fileInputRef = useRef(null);
    const markerRef = useRef(null);

    const [formData, setFormData] = useState({
        title: '',
        property_type: 'APARTMENT',
        description: '',
        country: 'Україна',
        city: '',
        address: '',
        price_per_night: 1000,
        max_guests: 2,
        bedrooms: 1,
        beds: 1,
        bathrooms: 1,
        amenities: [], 
        policy: {
            check_in_time: '14:00',
            check_out_time: '12:00',
            minimum_age: 18,
            children_allowed: true,
            pets_allowed: true,
        },
        cancellation_policy: 'FLEXIBLE' 
    });

    // ИНИЦИАЛИЗАЦИЯ КООРДИНАТ ЧИСЛАМИ (чтобы карта не ломалась)
    const [coordinates, setCoordinates] = useState({ latitude: 50.4501, longitude: 30.5234 });
    const [loading, setLoading] = useState(true);
    const [isSaving, setIsSaving] = useState(false);

    useEffect(() => {
        const loadInitialData = async () => {
            try {
                const amenitiesData = await getAmenities();
                setAllAmenities(amenitiesData.results || amenitiesData);

                if (!isNew) {
                    const data = await getPropertyById(id);
                    setFormData({
                        ...formData,
                        title: data.title || '',
                        description: data.description || '',
                        city: data.city || '',
                        country: data.country || '',
                        address: data.address || '',
                        price_per_night: data.rental_units?.[0]?.price_per_night || 1000,
                        max_guests: data.rental_units?.[0]?.max_guests || 2,
                        amenities: data.amenities?.map(a => a.id) || [],
                        policy: data.policy || formData.policy,
                        cancellation_policy: data.cancellation_policy || 'FLEXIBLE'
                    });
                    
                    if (data.latitude && data.longitude) {
                        setCoordinates({ 
                            latitude: Number(data.latitude), 
                            longitude: Number(data.longitude) 
                        });
                    }
                }
            } catch (err) {
                console.error('Помилка завантаження:', err);
                if (err.response?.status === 404) {
                    alert('Об\'єкт не знайдено. Можливо, його видалено.');
                    navigate('/owner/dashboard');
                }
            } finally {
                setLoading(false);
            }
        };
        loadInitialData();
    }, [id, isNew, navigate]);

    const handleChange = (e) => {
        setFormData({ ...formData, [e.target.name]: e.target.value });
    };

    const handlePolicyChange = (e) => {
        setFormData({
            ...formData,
            policy: { ...formData.policy, [e.target.name]: e.target.value }
        });
    };

    const handleAmenityToggle = (amenityId) => {
        const isSelected = formData.amenities.includes(amenityId);
        setFormData({
            ...formData,
            amenities: isSelected 
                ? formData.amenities.filter(id => id !== amenityId)
                : [...formData.amenities, amenityId]
        });
    };

    // Обработка выбора фото
    const handleImageChange = (e) => {
        const files = Array.from(e.target.files);
        const newImages = files.map(file => ({
            file,
            preview: URL.createObjectURL(file)
        }));
        setSelectedImages(prev => [...prev, ...newImages]);
    };

    const removeImage = (index) => {
        setSelectedImages(prev => prev.filter((_, i) => i !== index));
    };

    const handleMapDrag = () => {
        const marker = markerRef.current;
        if (marker) {
            const { lat, lng } = marker.getLatLng();
            setCoordinates({ latitude: lat, longitude: lng });
        }
    };

    const handleSave = async () => {
        setIsSaving(true);
        
        const payload = {
            title: formData.title,
            property_type: formData.property_type,
            description: formData.description,
            country: formData.country,
            city: formData.city,
            address: formData.address,
            latitude: coordinates.latitude,
            longitude: coordinates.longitude,
            amenities: formData.amenities,
            policy: formData.policy,
            cancellation_policy: formData.cancellation_policy,
            price_per_night: parseFloat(formData.price_per_night),
            // Если создаем новый, добавляем вложенный rental_unit
            ...(isNew && {
                rental_units: [{
                    title: 'Стандартний номер',
                    price_per_night: parseFloat(formData.price_per_night),
                    max_guests: parseInt(formData.max_guests),
                    bedrooms: parseInt(formData.bedrooms),
                    beds: parseInt(formData.beds),
                    bathrooms: parseInt(formData.bathrooms),
                    amenities: formData.amenities,
                    is_published: true,
                }]
            }),
            owner: user.id
        };

        try {
            if (isNew) {
                await createProperty(payload);
            } else {
                await updateProperty(id, payload);
            }

            if (selectedImages.length > 0) {
                console.log('Фото готові до завантаження:', selectedImages);
                // Здесь будет логика отправки FormData, если бэкенд поддерживает
            }

            navigate('/owner/dashboard');
        } catch (err) {
            console.error('Помилка збереження:', err.response?.data);
            alert(`Помилка: ${JSON.stringify(err.response?.data)}`);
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

                <div className="owner-form-layout">
                    {/* ЛЕВАЯ КОЛОНКА */}
                    <div className="owner-form-col">
                        <h2 className="owner-form-title">Основна інформація</h2>
                        <div className="form-row-grid">
                            <div className="dark-input-box">
                                <label>Назва об'єкту</label>
                                <input type="text" name="title" value={formData.title} onChange={handleChange} />
                            </div>
                            <div className="dark-input-box">
                                <label>Тип об'єкта *</label>
                                <select name="property_type" value={formData.property_type} onChange={handleChange}>
                                    <option value="APARTMENT">Апартаменти</option>
                                    <option value="HOUSE">Будинок</option>
                                    <option value="HOTEL">Готель</option>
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

                        {/* УБРАНА НАДПИСЬ ПРО БД */}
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
                                <input type="time" name="check_in_time" value={formData.policy.check_in_time} onChange={handlePolicyChange} />
                            </div>
                            <div className="dark-input-box small">
                                <label>Виїзд</label>
                                <input type="time" name="check_out_time" value={formData.policy.check_out_time} onChange={handlePolicyChange} />
                            </div>
                            <div className="dark-input-box small">
                                <label>Мін. вік</label>
                                <input type="number" name="minimum_age" value={formData.policy.minimum_age} onChange={handlePolicyChange} />
                            </div>
                            <div className="dark-input-box small">
                                <label>Тварини</label>
                                <select name="pets_allowed" value={formData.policy.pets_allowed} onChange={handlePolicyChange}>
                                    <option value={true}>Дозволено</option>
                                    <option value={false}>Заборонено</option>
                                </select>
                            </div>
                        </div>

                        <h2 className="owner-form-title" style={{ marginTop: '30px' }}>Галерея</h2>
                        
                        {/* ПРЕВЬЮ ФОТО */}
                        {selectedImages.length > 0 && (
                            <div className="image-preview-grid">
                                {selectedImages.map((img, index) => (
                                    <div key={index} className="image-preview-item">
                                        <img src={img.preview} alt="preview" />
                                        <button type="button" onClick={() => removeImage(index)} className="btn-remove-img">✕</button>
                                    </div>
                                ))}
                            </div>
                        )}

                        {/* ИНПУТ ДЛЯ ФОТО */}
                        <input 
                            type="file" 
                            multiple 
                            accept="image/*" 
                            ref={fileInputRef} 
                            onChange={handleImageChange} 
                            style={{ display: 'none' }} 
                        />
                        
                        <button 
                            type="button" 
                            className="btn-upload-photo" 
                            onClick={() => fileInputRef.current.click()}
                        >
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

                        {/* КАРТА С ПОДСКАЗКОЙ */}
                        <div className="dark-map-wrapper">
                            <label style={{ color: '#F6EAD4', fontSize: '13px', marginBottom: '10px', display: 'block' }}>
                                Додайте через карту (перетягніть маркер, щоб вказати точне розташування)
                            </label>
                            <div style={{ height: '200px', borderRadius: '12px', overflow: 'hidden' }}>
                                <MapContainer 
                                    center={[Number(coordinates.latitude) || 50.4501, Number(coordinates.longitude) || 30.5234]} 
                                    zoom={13} 
                                    style={{ height: '100%', width: '100%' }}
                                >
                                    <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                                    <Marker 
                                        draggable={true} 
                                        eventHandlers={{ dragend: handleMapDrag }} 
                                        position={[Number(coordinates.latitude) || 50.4501, Number(coordinates.longitude) || 30.5234]} 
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
                        </div>

                        <button type="button" className="owner-save-btn" onClick={handleSave} disabled={isSaving}>
                            {isSaving ? 'Збереження...' : (isNew ? 'Створити гніздечко' : 'Зберегти зміни')}
                        </button>
                    </div>
                </div>
            </div>
        </div>
    );
};

export default OwnerPropertyDetails;