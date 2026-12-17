import axiosClient from './axiosClient';

export const getProperties = async (params = {}) => {
    const query = new URLSearchParams();

    Object.entries(params).forEach(([key, value]) => {
        if (value === '' || value === null || value === undefined) return;

        if (Array.isArray(value)) {
            value.forEach((item) => {
                if (item !== '' && item !== null && item !== undefined) {
                    query.append(key, item);
                }
            });
        } else {
            query.append(key, value);
        }
    });

    const qs = query.toString();
    const response = await axiosClient.get(`/api/properties/${qs ? `?${qs}` : ''}`);
    return response.data;
};

export const getPropertyById = async (id) => {
    const response = await axiosClient.get(`/api/properties/${id}/`);
    return response.data;
};

// Добавьте эту функцию, если её ещё нет:
export const getOwnerProperties = async () => {
    const response = await axiosClient.get('/api/owner/properties/');
    return Array.isArray(response.data) ? response.data : response.data.results || [];
};

export const getAmenities = async () => {
    const response = await axiosClient.get('/api/amenities/');
    return response.data;
};

export const createProperty = async (data) => {
    const response = await axiosClient.post('/api/properties/', data);
    return response.data;
};

export const updateProperty = async (id, data) => {
    const response = await axiosClient.patch(`/api/properties/${id}/`, data);
    return response.data;
};