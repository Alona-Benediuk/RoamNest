import axiosClient from './axiosClient';

export const getFavorites = async () => {
    const response = await axiosClient.get('/api/favorites/');
    return response.data;
};

export const getPaymentMethods = async () => {
    const response = await axiosClient.get('/api/payment-methods/');
    return response.data;
};