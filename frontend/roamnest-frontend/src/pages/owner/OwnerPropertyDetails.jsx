import { useParams, useNavigate } from 'react-router-dom';
import { useEffect, useState, useRef } from 'react';
import { MapContainer, TileLayer, Marker } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import {
    getOwnerProperties,
    createProperty,
    updateProperty,
    getAmenities,
} from '../../api/properties';
import axiosClient from '../../api/axiosClient';

const OwnerPropertyDetails = () => {
    const { id } = useParams();
    const navigate = useNavigate();

    const isNew = !id || id === 'new';

    const [allAmenities, setAllAmenities] = useState([]);
    const [selectedImages, setSelectedImages] = useState([]);
    const fileInputRef = useRef(null);
    const markerRef = useRef(null);

    const [rentalUnitId, setRentalUnitId] = useState(null);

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
            smoking_allowed: false,
        },
    });

    const [coordinates, setCoordinates] = useState({ latitude: 50.4501, longitude: 30.5234 });
    const [loading, setLoading] = useState(true);
    const [isSaving, setIsSaving] = useState(false);

    useEffect(() => {
        const loadInitialData = async () => {
            try {
                const amenitiesData = await getAmenities();
                setAllAmenities(Array.isArray(amenitiesData) ? amenitiesData : amenitiesData.results || []);

                if (!isNew) {
                    // Используем GET /api/owner/properties/ (контракт 8.1), а не публичный /api/properties/{id}/
                    const ownerList = await getOwnerProperties();
                    const data = ownerList.find((p) => String(p.id) === String(id));

                    if (!data) {
                        alert('Об\'єкт не знайдено серед ваших об\'єктів.');
                        navigate('/owner/dashboard');
                        return;
                    }

                    const unit = data.rental_units?.[0] || null;
                    if (unit) setRentalUnitId(unit.id);

                    setFormData((prev) => ({
                        ...prev,
                        title: data.title || '',
                        property_type: data.property_type || 'APARTMENT',
                        description: data.description || '',
                        city: data.city || '',
                        country: data.country || 'Україна',
                        address: data.address || '',
                        price_per_night: unit?.price_per_night ?? 1000,
                        max_guests: unit?.max_guests ?? 2,
                        bedrooms: unit?.bedrooms ?? 1,
                        beds: unit?.beds ?? 1,
                        bathrooms: unit?.bathrooms ?? 1,
                        amenities: data.amenities?.map((a) => a.id) || [],
                        policy: data.policy
                            ? {
                                  check_in_time: data.policy.check_in_time
                                      ? data.policy.check_in_time.slice(0, 5)
                                      : '14:00',
                                  check_out_time: data.policy.check_out_time
                                      ? data.policy.check_out_time.slice(0, 5)
                                      : '12:00',
                                  minimum_age: data.policy.minimum_age ?? 18,
                                  children_allowed: data.policy.children_allowed ?? true,
                                  pets_allowed: data.policy.pets_allowed ?? true,
                                  smoking_allowed: data.policy.smoking_allowed ?? false,
                              }
                            : prev.policy,
                    }));

                    if (data.latitude != null && data.longitude != null) {
                        setCoordinates({
                            latitude: Number(data.latitude),
                            longitude: Number(data.longitude),
                        });
                    }
                }
            } catch (err) {
                console.error('Помилка завантаження об\'єкта власника:', err);
                if (err?.response?.status === 404) {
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
        const val = e.target.name === 'pets_allowed' ? e.target.value === 'true' : e.target.value;
        setFormData({
            ...formData,
            policy: { ...formData.policy, [e.target.name]: val },
        });
    };

    const handleAmenityToggle = (amenityId) => {
        const isSelected = formData.amenities.includes(amenityId);
        setFormData({
            ...formData,
            amenities: isSelected
                ? formData.amenities.filter((item) => item !== amenityId)
                : [...formData.amenities, amenityId],
        });
    };

    const handleImageChange = (e) => {
        const files = Array.from(e.target.files || []);
        const newImages = files.map((file) => ({
            file,
            preview: URL.createObjectURL(file),
        }));
        setSelectedImages((prev) => [...prev, ...newImages]);
    };

    const removeImage = (index) => {
        setSelectedImages((prev) => prev.filter((_, i) => i !== index));
    };

    const handleMapDrag = () => {
        const marker = markerRef.current;
        if (marker) {
            const { lat, lng } = marker.getLatLng();
            setCoordinates({ latitude: lat, longitude: lng });
        }
    };

    const uploadImages = async (propertyId) => {
        for (let i = 0; i < selectedImages.length; i++) {
            const img = selectedImages[i];
            const fd = new FormData();
            fd.append('image', img.file);
            if (i === 0) fd.append('is_main', 'true');

            await axiosClient.post(`/api/properties/${propertyId}/images/`, fd, {
                headers: { 'Content-Type': 'multipart/form-data' },
            });
        }
    };

    const handleSave = async () => {
        setIsSaving(true);
        try {
            // 1. Поля самого Property (контракт 4.2 / 4.4)
            const propertyPayload = {
                title: formData.title,
                property_type: formData.property_type,
                description: formData.description,
                country: formData.country,
                city: formData.city,
                address: formData.address,
                latitude: Number(coordinates.latitude),
                longitude: Number(coordinates.longitude),
                amenities: formData.amenities.map(Number),
            };

            let propertyId = id;

            if (isNew) {
                const created = await createProperty(propertyPayload);
                propertyId = created.id;
            } else {
                await updateProperty(id, propertyPayload);
            }

            // 2. RentalUnit (комната) — создаём при новом или обновляем при редактировании (контракт 4.8.2 / 4.8.4)
            const roomPayload = {
                title: 'Стандартний номер',
                room_type: formData.property_type,
                price_per_night: parseFloat(formData.price_per_night),
                max_guests: parseInt(formData.max_guests, 10),
                bedrooms: parseInt(formData.bedrooms, 10),
                beds: parseInt(formData.beds, 10),
                bathrooms: parseInt(formData.bathrooms, 10),
                rooms_count: 1,
                amenities: formData.amenities.map(Number),
                is_published: false, // для NEW-объекта true нельзя до публикации админом
            };

            if (isNew || !rentalUnitId) {
                await axiosClient.post(`/api/properties/${propertyId}/rooms/`, roomPayload);
            } else {
                await axiosClient.patch(`/api/properties/rooms/${rentalUnitId}/`, roomPayload);
            }

            // 3. Policy (контракт 4.10.2 / 4.10.3)
            const policyPayload = {
                check_in_time: `${formData.policy.check_in_time}:00`,
                check_out_time: `${formData.policy.check_out_time}:00`,
                minimum_age: parseInt(formData.policy.minimum_age, 10) || 18,
                children_allowed: Boolean(formData.policy.children_allowed),
                pets_allowed: Boolean(formData.policy.pets_allowed),
                smoking_allowed: Boolean(formData.policy.smoking_allowed),
            };

            try {
                await axiosClient.patch(`/api/properties/${propertyId}/policy/`, policyPayload);
            } catch (policyErr) {
                if (policyErr?.response?.status === 404) {
                    await axiosClient.post(`/api/properties/${propertyId}/policy/`, policyPayload);
                }
            }

            // 4. Фото (контракт 5.2)
            if (selectedImages.length > 0 && propertyId) {
                await uploadImages(propertyId);
            }

            navigate('/owner/dashboard');
        } catch (err) {
            console.error('Помилка збереження:', err?.response?.data || err);
            alert(`Помилка: ${JSON.stringify(err?.response?.data || err.message)}`);
        } finally {
            setIsSaving(false);
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;

    return (
        <div className="owner-create-page">
            <div className="container">
                <button
                    className="btn-back-pill-white"
                    onClick={() => navigate('/owner/dashboard')}
                    style={{ marginBottom: '20px' }}
                >
                    ↩ Назад
                </button>

                <div className="owner-form-layout">
                    {/* ЛЕВАЯ КОЛОНКА */}
                    <div className="owner-form-col">
                        <h2 className="owner-form-title">Основна інформація</h2>
                        <div className="form-row-grid">
                            <div className="dark-input-box">
                                <label>Назва об'єкту</label>
                                <input
                                    type="text"
                                    name="title"
                                    value={formData.title}
                                    onChange={handleChange}
                                />
                            </div>
                            <div className="dark-input-box">
                                <label>Тип об'єкта *</label>
                                <select
                                    name="property_type"
                                    value={formData.property_type}
                                    onChange={handleChange}
                                >
                                    <option value="APARTMENT">Апартаменти</option>
                                    <option value="HOUSE">Будинок</option>
                                    <option value="HOTEL">Готель</option>
                                    <option value="HOSTEL">Хостел</option>
                                    <option value="ROOM">Кімната</option>
                                    <option value="VILLA">Вілла</option>
                                </select>
                            </div>
                        </div>

                        <div className="dark-input-box full-width" style={{ marginTop: '15px' }}>
                            <label>Опис</label>
                            <textarea
                                name="description"
                                value={formData.description}
                                onChange={handleChange}
                                rows="4"
                            />
                        </div>

                        <h2 className="owner-form-title" style={{ marginTop: '30px' }}>
                            Місткість та планування
                        </h2>
                        <div className="capacity-grid">
                            <div className="dark-input-box small">
                                <label>Максимальна кількість гостей</label>
                                <div className="input-with-icon">
                                    <span>👥</span>{' '}
                                    <input
                                        type="number"
                                        name="max_guests"
                                        value={formData.max_guests}
                                        onChange={handleChange}
                                    />
                                </div>
                            </div>
                            <div className="dark-input-box small">
                                <label>Кількість спалень</label>
                                <div className="input-with-icon">
                                    <span>🛏️</span>{' '}
                                    <input
                                        type="number"
                                        name="bedrooms"
                                        value={formData.bedrooms}
                                        onChange={handleChange}
                                    />
                                </div>
                            </div>
                            <div className="dark-input-box small">
                                <label>Кількість ліжок</label>
                                <div className="input-with-icon">
                                    <span>🛌</span>{' '}
                                    <input
                                        type="number"
                                        name="beds"
                                        value={formData.beds}
                                        onChange={handleChange}
                                    />
                                </div>
                            </div>
                            <div className="dark-input-box small">
                                <label>Кількість ванних кімнат</label>
                                <div className="input-with-icon">
                                    <span>🚿</span>{' '}
                                    <input
                                        type="number"
                                        name="bathrooms"
                                        value={formData.bathrooms}
                                        onChange={handleChange}
                                    />
                                </div>
                            </div>
                        </div>

                        <h2 className="owner-form-title" style={{ marginTop: '30px' }}>
                            Зручності
                        </h2>
                        <div className="dark-input-box full-width">
                            <div className="amenities-checkbox-grid">
                                {allAmenities.map((amenity) => (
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

                        <h2 className="owner-form-title" style={{ marginTop: '30px' }}>
                            Правила дому та безпека
                        </h2>
                        <div className="rules-input-row">
                            <div className="dark-input-box small">
                                <label>Заїзд</label>
                                <input
                                    type="time"
                                    name="check_in_time"
                                    value={formData.policy.check_in_time}
                                    onChange={handlePolicyChange}
                                />
                            </div>
                            <div className="dark-input-box small">
                                <label>Виїзд</label>
                                <input
                                    type="time"
                                    name="check_out_time"
                                    value={formData.policy.check_out_time}
                                    onChange={handlePolicyChange}
                                />
                            </div>
                            <div className="dark-input-box small">
                                <label>Мін. вік</label>
                                <input
                                    type="number"
                                    name="minimum_age"
                                    value={formData.policy.minimum_age}
                                    onChange={handlePolicyChange}
                                />
                            </div>
                            <div className="dark-input-box small">
                                <label>Тварини</label>
                                <select
                                    name="pets_allowed"
                                    value={formData.policy.pets_allowed}
                                    onChange={handlePolicyChange}
                                >
                                    <option value={true}>Дозволено</option>
                                    <option value={false}>Заборонено</option>
                                </select>
                            </div>
                        </div>

                        <h2 className="owner-form-title" style={{ marginTop: '30px' }}>
                            Галерея
                        </h2>

                        {selectedImages.length > 0 && (
                            <div className="image-preview-grid">
                                {selectedImages.map((img, index) => (
                                    <div key={index} className="image-preview-item">
                                        <img src={img.preview} alt="preview" />
                                        <button
                                            type="button"
                                            onClick={() => removeImage(index)}
                                            className="btn-remove-img"
                                        >
                                            ✕
                                        </button>
                                    </div>
                                ))}
                            </div>
                        )}

                        <input
                            type="file"
                            multiple
                            accept="image/jpeg,image/png,image/webp"
                            ref={fileInputRef}
                            onChange={handleImageChange}
                            style={{ display: 'none' }}
                        />

                        <button
                            type="button"
                            className="btn-upload-photo"
                            onClick={() => fileInputRef.current?.click()}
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
                                <input
                                    type="text"
                                    name="country"
                                    value={formData.country}
                                    onChange={handleChange}
                                />
                            </div>
                            <div className="dark-input-box">
                                <label>Місто</label>
                                <input
                                    type="text"
                                    name="city"
                                    value={formData.city}
                                    onChange={handleChange}
                                />
                            </div>
                        </div>
                        <div className="dark-input-box full-width" style={{ marginTop: '15px' }}>
                            <label>Адреса</label>
                            <input
                                type="text"
                                name="address"
                                value={formData.address}
                                onChange={handleChange}
                            />
                        </div>

                        <div className="dark-map-wrapper">
                            <label
                                style={{
                                    color: '#F6EAD4',
                                    fontSize: '13px',
                                    marginBottom: '10px',
                                    display: 'block',
                                }}
                            >
                                Додайте через карту (перетягніть маркер, щоб вказати точне розташування)
                            </label>
                            <div style={{ height: '200px', borderRadius: '12px', overflow: 'hidden' }}>
                                <MapContainer
                                    center={[
                                        Number(coordinates.latitude) || 50.4501,
                                        Number(coordinates.longitude) || 30.5234,
                                    ]}
                                    zoom={13}
                                    style={{ height: '100%', width: '100%' }}
                                >
                                    <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                                    <Marker
                                        draggable={true}
                                        eventHandlers={{ dragend: handleMapDrag }}
                                        position={[
                                            Number(coordinates.latitude) || 50.4501,
                                            Number(coordinates.longitude) || 30.5234,
                                        ]}
                                        ref={markerRef}
                                    />
                                </MapContainer>
                            </div>
                        </div>

                        <h2 className="owner-form-title" style={{ marginTop: '30px' }}>
                            Ціни
                        </h2>
                        <div className="dark-input-box full-width">
                            <label>Ціна за ніч</label>
                            <div className="input-with-icon">
                                <span>$</span>{' '}
                                <input
                                    type="number"
                                    name="price_per_night"
                                    value={formData.price_per_night}
                                    onChange={handleChange}
                                />
                            </div>
                        </div>

                        <button
                            type="button"
                            className="owner-save-btn"
                            onClick={handleSave}
                            disabled={isSaving}
                        >
                            {isSaving
                                ? 'Збереження...'
                                : isNew
                                ? 'Створити гніздечко'
                                : 'Зберегти зміни'}
                        </button>
                    </div>
                </div>
            </div>
        </div>
    );
};

export default OwnerPropertyDetails;