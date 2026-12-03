import axiosClient from './axiosClient';

export const getFavorites = async () => {
    const response = await axiosClient.get('/api/favorites/');
    return response.data;
};

export const addFavorite = async (propertyId) => {
    const response = await axiosClient.post(`/api/properties/${propertyId}/favorite/`);
    return response.data;
};

export const removeFavorite = async (propertyId) => {
    await axiosClient.delete(`/api/properties/${propertyId}/favorite/`);
};