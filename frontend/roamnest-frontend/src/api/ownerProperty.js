import axiosClient from './axiosClient';
import { getOwnerProperties } from './owner';
import { getPropertyById } from './properties';

// Своє житло (навіть неопубліковане, статус NEW) беремо зі списку власника,
// бо публічне /api/properties/:id/ віддає лише опубліковане. Чуже — з публічного.
export const getOwnerPropertyById = async (id, userId) => {
    if (userId) {
        try {
            const data = await getOwnerProperties(userId);
            const list = Array.isArray(data) ? data : data?.results || [];
            const own = list.find((p) => String(p.id) === String(id));
            if (own) return own;
        } catch {
            // якщо не вдалося — спробуємо публічний запит нижче
        }
    }
    return getPropertyById(id);
};

// кімната
export const updateRoom = async (roomId, data) => {
    const response = await axiosClient.patch(`/api/properties/rooms/${roomId}/`, data);
    return response.data;
};

// правила проживання: створити (якщо ще немає) або оновити
export const savePolicy = async (propertyId, data, exists) => {
    const url = `/api/properties/${propertyId}/policy/`;
    const response = exists ? await axiosClient.patch(url, data) : await axiosClient.post(url, data);
    return response.data;
};

// rentalUnitId — якщо фото належить конкретному номеру (готель)
export const uploadPropertyImage = async (propertyId, file, isMain = false, rentalUnitId = null) => {
    const form = new FormData();
    form.append('image', file);
    form.append('is_main', isMain ? 'true' : 'false');
    if (rentalUnitId) form.append('rental_unit', rentalUnitId);
    const response = await axiosClient.post(`/api/properties/${propertyId}/images/`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
};

export const deletePropertyImage = async (propertyId, imageId) => {
    await axiosClient.delete(`/api/properties/${propertyId}/images/${imageId}/`);
};

export const createRoom = async (propertyId, data) => {
    const response = await axiosClient.post(`/api/properties/${propertyId}/rooms/`, data);
    return response.data;
};

export const getCategories = async () => {
    const response = await axiosClient.get('/api/categories/');
    return response.data;
};